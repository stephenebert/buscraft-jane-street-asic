# SPDX-License-Identifier: Apache-2.0
"""Synthetic recovery receipts test reporting guards, not physical correctness."""
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import shutil
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from experiments.hardware_physical import recover_precheck as recovery
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'test'))
from historical_rtl_fixture import byteops40_source


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n')


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.output, self.monitor = self.root / 'execution', self.root / 'monitor'
        self.physical, self.assets = self.root / 'physical', self.root / 'assets'
        for path in (self.output, self.monitor, self.physical, self.assets): path.mkdir()
        p = recovery.precheck
        physical_completion = dict(status='passed', exit_code=0, image='physical-image', container_id='physical-id',
            state=dict(Status='exited', Running=False, ExitCode=0, OOMKilled=False, Error=''))
        for name, value in {'completion.json': physical_completion, 'preparation.json': {},
            'preflight.json': {}, 'preflight-resolved.json': {}, 'runs/candidate/resolved.json': {},
            'runs/candidate/final/metrics.json': {}, 'input/config.json': {},
            'input/optimization.json': {'profile': 'setup-margin-2ns'}}.items(): save(self.physical / name, value)
        for name in ('run-in-container.sh', 'verify_environment.py', 'input/src/config.json', 'input/docs/info.md',
                     'input/info.yaml', 'tools/check.py'):
            write(self.output / name, 'synthetic ' + name)
        shutil.copyfile(p.__file__, self.output / 'runner.py')
        rtl = {}
        for name, digest in p.RTL.items():
            short = Path(name).name
            # Recovery belongs to the recorded old 40 MHz circuit. Never use
            # evolving production RTL or relax the collector's source guard.
            original = byteops40_source(short).read_bytes()
            for directory in (self.physical / 'input', self.output / 'input/src'):
                directory.mkdir(parents=True, exist_ok=True)
                (directory / short).write_bytes(original)
                self.assertEqual(recovery.sha(directory / short), digest, name)
            rtl[short] = digest
        command = ['docker', '--host', 'unix:///var/run/docker.sock', 'run', '--rm',
            '--pull', 'never', '--network', 'none', '--mount',
            'type=bind,source=' + str(self.assets) + ',target=/work,readonly', '--mount',
            'type=bind,source=' + str(self.output) + ',target=/output', '--workdir', '/output',
            '--entrypoint', 'bash', p.IMAGE, '/output/run-in-container.sh', 'precheck']
        record = dict(schema='buscraft-hardware-official-precheck-preparation-v1', baseline_commit=p.BASELINE,
            clock_mhz=40, expected_checks=p.CHECKS, image=p.IMAGE, physical_image='physical-image',
            assets=str(self.assets), network='none', command=command, physical_run=str(self.physical),
            rtl_sha256=rtl, metadata_sha256=recovery.sha(self.output / 'input/info.yaml'),
            runner_sha256=recovery.sha(self.output / 'runner.py'),
            official_tool_sha256={'check.py': recovery.sha(self.output / 'tools/check.py')},
            execution_input_sha256={name: recovery.sha(self.output / name) for name in
                ('run-in-container.sh', 'verify_environment.py', 'input/src/config.json', 'input/docs/info.md')})
        for name, key in (('preparation.json', 'physical_preparation_sha256'),
                          ('preflight.json', 'preflight_sha256'), ('preflight-resolved.json', 'preflight_resolved_sha256'),
                          ('input/config.json', 'config_sha256'), ('input/optimization.json', 'physical_optimization_sha256')):
            record[key] = recovery.sha(self.physical / name)
        save(self.output / 'preparation.json', record)
        original = dict(schema='buscraft-hardware-official-precheck-result-v1', status='running',
            started_unix=datetime(2026, 10, 30, 3, 0, tzinfo=timezone.utc).timestamp(), command=command,
            preparation_sha256=recovery.sha(self.output / 'preparation.json'), input_sha256={}, physical_evidence={})
        for kind in ('gds', 'lef'):
            source = self.physical / 'runs/candidate/final' / kind / (p.TOP + '.' + kind)
            write(source, 'synthetic ' + kind)
            shutil.copyfile(source, self.output / 'input' / source.name)
            original['input_sha256'][str(source)] = recovery.sha(source)
        for name in ('completion.json', 'preflight.json', 'preflight-resolved.json',
                     'runs/candidate/resolved.json', 'runs/candidate/final/metrics.json'):
            source = self.physical / name
            snapshot = self.output / 'physical-evidence' / source.name
            snapshot.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, snapshot)
            original['physical_evidence'][str(source)] = dict(sha256=recovery.sha(source), snapshot=str(snapshot))
        save(self.output / 'report.json', original)
        write(self.output / 'precheck.log', 'interrupted wrapper log\n')
        save(self.output / 'environment.json', {'status': 'ready'})
        for source, target in (('report.json', 'precheck03-report-at-attachment.json'),
                               ('precheck.log', 'precheck03-wrapper-log-at-attachment.log')):
            shutil.copyfile(self.output / source, self.monitor / target)
        cid = 'f' * 64
        identity = dict(id=cid, image=p.IMAGE, path='bash', args=['/output/run-in-container.sh', 'precheck'],
            network='none', workdir='/output', mounts=[
                dict(Type='bind', Source=str(self.output), Destination='/output', RW=True),
                dict(Type='bind', Source=str(self.assets), Destination='/work', RW=False)],
            state=dict(StartedAt='2026-10-30T03:00:00Z', Running=True, OOMKilled=False, Error=''))
        for name in ('precheck03-report-at-attachment.json', 'precheck03-wrapper-log-at-attachment.log'):
            identity[name + '_sha256'] = recovery.sha(self.monitor / name)
        start = dict(schema='buscraft-existing-container-monitor-v1', container_id=cid, pid=123,
            started_at_utc='2026-10-30T03:00:01Z')
        write(self.monitor / 'monitor-precheck03.py', '# synthetic monitor\n')
        write(self.monitor / 'precheck03-container.log', 'synthetic container log\n')
        completion = dict(start, finished_at_utc='2026-10-30T03:02:00Z', container_exit_code=0,
            docker_wait_returncode=0, docker_logs_returncode=0, docker_wait_stdout='0\n', docker_wait_stderr='',
            log_sha256=recovery.sha(self.monitor / 'precheck03-container.log'))
        for name, value in (('precheck03-container-identity.json', identity),
                            ('precheck03-monitor-start.json', start), ('precheck03-container-completion.json', completion)):
            save(self.monitor / name, value)
        tree = ET.Element('testsuites')
        suite = ET.SubElement(tree, 'testsuite')
        for name in p.CHECKS: ET.SubElement(suite, 'testcase', name=name, time='1.0')
        self.xml = self.output / 'tools/precheck/reports/results.xml'
        self.xml.parent.mkdir(parents=True)
        ET.ElementTree(tree).write(self.xml)

    def collect(self):
        return recovery.collect(self.output, self.monitor)

    def test_complete_proof_is_additive_and_revalidated(self):
        original = (self.output / 'report.json').read_bytes()
        partial = (self.output / 'precheck.log').read_bytes()
        result = self.collect()
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(len(result['checks']), 9)
        self.assertFalse(result['recovery']['original_wrapper_exit_available'])
        report = self.root / 'recovered.json'
        save(report, result)
        self.assertEqual(recovery.verify_recovered(self.output, report), result)
        self.assertEqual((self.output / 'report.json').read_bytes(), original)
        self.assertEqual((self.output / 'precheck.log').read_bytes(), partial)

    def test_missing_nonzero_or_boolean_exit_is_never_success(self):
        path = self.monitor / 'precheck03-container-completion.json'
        original = recovery.read(path)
        for name in ('docker_wait_returncode', 'docker_logs_returncode', 'container_exit_code'):
            for value in (None, 1, False):
                modified = dict(original)
                if value is None: modified.pop(name)
                else: modified[name] = value
                save(path, modified)
                with self.subTest(name=name, value=value), self.assertRaises(ValueError): self.collect()
        save(path, dict(original, docker_wait_stdout='137\n'))
        with self.assertRaises(ValueError): self.collect()

    def test_docker_nanosecond_timestamp_is_accepted(self):
        path = self.monitor / 'precheck03-container-identity.json'
        identity = recovery.read(path)
        identity['state']['StartedAt'] = '2026-10-30T03:00:00.556974804Z'
        save(path, identity)
        self.assertEqual(self.collect()['status'], 'passed')
        self.assertAlmostEqual(recovery.timestamp(identity['state']['StartedAt']),
            recovery.timestamp('2026-10-30T03:00:00Z') + 0.556974804)

    def test_malformed_or_future_container_timestamp_is_rejected(self):
        path = self.monitor / 'precheck03-container-identity.json'
        identity = recovery.read(path)
        for value in ('2026-10-30T03:00:00.1234567890Z', '2026-10-30T03:00:00.',
                      '2026-10-30T03:00:00', '2026-10-30T03:00:00.xyzZ',
                      '2026-10-30T03:00:02.000000001Z'):
            identity['state']['StartedAt'] = value
            save(path, identity)
            with self.subTest(value=value), self.assertRaises(ValueError): self.collect()

    def test_missing_completion_or_xml_is_not_a_pass(self):
        path = self.monitor / 'precheck03-container-completion.json'
        original = path.read_bytes()
        path.unlink()
        with self.assertRaises(FileNotFoundError): self.collect()
        path.write_bytes(original)
        self.xml.unlink()
        with self.assertRaises(FileNotFoundError): self.collect()

    def test_changed_input_is_rejected(self):
        write(self.output / 'input' / (recovery.precheck.TOP + '.gds'), 'changed layout')
        with self.assertRaisesRegex(ValueError, 'changed or missing evidence'): self.collect()

    def test_changed_original_report_reference_is_rejected(self):
        path = self.output / 'report.json'
        save(path, dict(recovery.read(path), extra='changed'))
        with self.assertRaisesRegex(ValueError, 'changed or missing evidence'): self.collect()

    def test_partial_log_is_preserved_and_checked(self):
        write(self.output / 'precheck.log', 'rewritten original log')
        with self.assertRaisesRegex(ValueError, 'changed or missing evidence'): self.collect()

    def test_wrong_image_network_mount_or_container_rejects(self):
        path = self.monitor / 'precheck03-container-identity.json'
        original = recovery.read(path)
        variants = [dict(original, image='other'), dict(original, network='bridge'), dict(original, id='e' * 64)]
        modified = copy.deepcopy(original)
        modified['mounts'][1]['RW'] = True
        variants.append(modified)
        for variant in variants:
            save(path, variant)
            with self.assertRaises(ValueError): self.collect()

    def test_failed_skipped_missing_or_duplicate_case_rejects(self):
        original = self.xml.read_bytes()
        for tag in ('failure', 'error', 'skipped'):
            tree = ET.fromstring(original)
            ET.SubElement(tree.find('.//testcase'), tag)
            ET.ElementTree(tree).write(self.xml)
            with self.assertRaises(ValueError): self.collect()
        for duplicate in (False, True):
            tree = ET.fromstring(original)
            suite = tree.find('testsuite')
            if duplicate: ET.SubElement(suite, 'testcase', name=recovery.precheck.CHECKS[0])
            else: suite.remove(suite[0])
            ET.ElementTree(tree).write(self.xml)
            with self.assertRaises(ValueError): self.collect()

    def test_forged_passing_report_does_not_bypass_proof(self):
        result = self.collect()
        result['checks'] = result['checks'][:-1]
        report = self.root / 'recovered.json'
        save(report, result)
        with self.assertRaisesRegex(ValueError, 'differs from independently checked'): recovery.verify_recovered(self.output, report)

    def test_changed_collector_identity_rejects(self):
        result = self.collect()
        result['recovery']['collector']['sha256'] = '0' * 64
        report = self.root / 'recovered.json'
        save(report, result)
        with self.assertRaisesRegex(ValueError, 'collector identity differs'): recovery.verify_recovered(self.output, report)

    def test_cli_rejects_output_inside_original_execution(self):
        report = self.output / 'new-recovered-report.json'
        original_files = {str(p.relative_to(self.output)): recovery.sha(p)
                          for p in self.output.rglob('*') if p.is_file()}
        arguments = ['recover_precheck.py', '--precheck-root', str(self.output),
                     '--monitor-root', str(self.monitor), '--output', str(report)]
        with patch.object(recovery.sys, 'argv', arguments):
            with self.assertRaisesRegex(ValueError, 'outside original execution evidence'):
                recovery.main()
        self.assertFalse(report.exists())
        self.assertEqual(original_files, {str(p.relative_to(self.output)): recovery.sha(p)
                                         for p in self.output.rglob('*') if p.is_file()})


if __name__ == '__main__':
    unittest.main()
