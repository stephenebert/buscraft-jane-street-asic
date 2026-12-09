# SPDX-License-Identifier: Apache-2.0
"""Retained observations must satisfy fixed expectations, not their own labels.

These tests only restore and alter temporary copies. They do not run RTL or
change the archived observations, summaries, firmware or production sources.
"""
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from experiments.jtag_flex import check_evidence as jtag
from experiments.spi_recovery import check_evidence as spi

ROOT = Path(__file__).resolve().parents[1]


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def archived_files(name):
    with tarfile.open(ROOT / 'results' / name) as archive:
        result = {}
        for member in archive:
            jtag.safe(member.name)
            assert member.isfile() and member.name not in result
            result[member.name] = archive.extractfile(member).read()
        return result


def write_files(root, files):
    for name, data in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def spi_fixture(root, files, report):
    files = dict(files)
    files['full/report.json'] = encoded(report)
    manifest = json.loads(files['manifest.json'])
    manifest['files'] = {name: dict(bytes=len(data), sha256=digest(data))
                         for name, data in files.items() if name != 'manifest.json'}
    files['manifest.json'] = encoded(manifest)
    results = root / 'results'
    results.mkdir()
    archive_path = results / 'spi_recovery_evidence.tar.gz'
    with tarfile.open(archive_path, 'w:gz') as archive:
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    summary = json.loads((ROOT / 'results/spi_recovery.json').read_text())
    summary['evidence'].update(sha256=spi.sha(archive_path), bytes=archive_path.stat().st_size,
                               full_report_sha256=digest(files['full/report.json']))
    (results / 'spi_recovery.json').write_bytes(encoded(summary))
    # Start from the historical snapshot. Tests may then introduce visible
    # helper drift without changing or qualifying the captured execution.
    write_files(root, {name: files['full/source/' + name]
                       for name in report['source_hashes']})


class SpiEvidenceControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = archived_files('spi_recovery_evidence.tar.gz')
        cls.report = json.loads(cls.files['full/report.json'])

    def test_retained_observations_reaudit_with_both_controls_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            spi_fixture(root, self.files, self.report)
            with patch.object(spi, 'ROOT', root):
                result = spi.verify()
            self.assertEqual(result['status'], 'passed')
            self.assertEqual(result['negative_controls_rejected'], 2)
            self.assertEqual(result['raw_runs_reaudited'], 47)
            self.assertEqual(result['uart_pairs_reaudited'], 8)
            self.assertEqual(result['current_source_differences'], {})

    def test_helper_drift_is_reported_without_reexecuting_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            spi_fixture(root, self.files, self.report)
            name = 'tools/protocol_program.py'
            path = root / name
            path.write_text('raise RuntimeError("this helper must not execute")\n')
            with patch.object(spi, 'ROOT', root):
                result = spi.verify()
            self.assertEqual(result['status'], 'passed')
            self.assertEqual(result['current_source_differences'], {
                name: dict(captured_sha256=self.report['source_hashes'][name], current_sha256=spi.sha(path))})
            self.assertFalse(result['current_helpers_executed'])
            self.assertTrue(result['current_production_rtl_matches'])

    def test_changed_captured_helper_or_current_rtl_is_fatal(self):
        for defect in ('captured-helper', 'current-rtl'):
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                files = dict(self.files)
                if defect == 'captured-helper':
                    files['full/source/tools/protocol_program.py'] += b'\n# changed\n'
                spi_fixture(root, files, self.report)
                if defect == 'current-rtl':
                    path = root / 'src/flex_core.v'
                    path.write_bytes(path.read_bytes() + b'\n// changed\n')
                with patch.object(spi, 'ROOT', root), self.assertRaisesRegex(
                        AssertionError, 'captured source differs|current production RTL differs'):
                    spi.verify()

    def test_self_consistent_passing_control_is_rejected(self):
        # Copy real successful pin observations into each control and update
        # its stored verdict plus every archive/summary digest. Equality with
        # that verdict must not replace the required failed-release outcome.
        accepted = next(run for run in self.report['simulations']
                        if run['name'] == 'accepted-e0-p1')
        for name in spi.NEGATIVE_CONTROLS:
            with self.subTest(control=name), tempfile.TemporaryDirectory() as folder:
                files = dict(self.files)
                report = copy.deepcopy(self.report)
                control = next(run for run in report['simulations'] if run['name'] == name)
                control['audit'] = copy.deepcopy(accepted['audit'])
                for leaf in ('trace.csv', 'meta.json', 'schedule.json', 'audit.json'):
                    files[f'full/{name}/{leaf}'] = files[f'full/accepted-e0-p1/{leaf}']
                root = Path(folder)
                spi_fixture(root, files, report)
                with patch.object(spi, 'ROOT', root), self.assertRaisesRegex(
                        AssertionError, 'negative control passed: ' + name):
                    spi.verify()

    def test_unrelated_failure_does_not_qualify_as_release_control(self):
        control = next(run for run in self.report['simulations']
                       if run['name'] == 'baseline-abort-control')
        with self.assertRaisesRegex(AssertionError, 'did not fail release bound'):
            spi.check_negative_control(control, dict(passed=False, failure_counts={'input_error': 1}))

    def test_control_cannot_be_omitted_duplicated_or_skipped_as_isolated(self):
        for defect in ('omit', 'duplicate', 'isolated'):
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as folder:
                report = copy.deepcopy(self.report)
                index = next(i for i, run in enumerate(report['simulations'])
                             if run['name'] == 'baseline-abort-control')
                if defect == 'omit':
                    report['simulations'].pop(index)
                elif defect == 'duplicate':
                    report['simulations'].append(copy.deepcopy(report['simulations'][index]))
                else:
                    report['simulations'][index]['alone'] = True
                root = Path(folder)
                spi_fixture(root, self.files, report)
                with patch.object(spi, 'ROOT', root), self.assertRaisesRegex(
                        AssertionError, 'negative control (coverage differs|was isolated)'):
                    spi.verify()


class JtagEvidencePlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = archived_files('jtag_flex_evidence.tar.gz')

    def restored(self, root):
        write_files(root, self.files)
        return root / 'primary'

    def test_retained_primary_and_repeat_reaudit(self):
        with tempfile.TemporaryDirectory() as folder:
            result = jtag.verify(ROOT / 'results/jtag_flex.json', Path(folder))
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['recomputed_audits'], 18)
        self.assertFalse(result['current_hardware_qualified'])
        self.assertFalse(result['current_production_rtl_matches'])
        self.assertEqual(result['source_versions'][0]['path'], 'src/flex_core.v')

    def test_self_consistent_pattern_substitution_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.restored(Path(folder))
            record = jtag.read(run / 'result.json')
            target, donor = record['positive_cases'][:2]
            original_name = target['name']
            target.update(copy.deepcopy(donor), name=original_name)
            for leaf in ('pins.csv', 'readback.csv', 'simulation.log', 'audit.json'):
                (run / original_name / leaf).write_bytes((run / donor['name'] / leaf).read_bytes())
            # The substituted bytes genuinely pass the result-supplied oracle.
            command = ('import json,sys;sys.path.insert(0,sys.argv[1]);'
                       'from experiments.jtag_flex.audit import audit;'
                       'print(json.dumps(audit(sys.argv[2],0,int(sys.argv[3],16),int(sys.argv[4],16))))')
            result = subprocess.run([sys.executable, '-I', '-B', '-c', command,
                                     str(run / 'source'), str(run / original_name),
                                     target['pattern']['idcode'], target['pattern']['bypass_tx']],
                                    capture_output=True, text=True, check=True, timeout=30)
            observed = json.loads(result.stdout)
            self.assertEqual(observed['status'], 'passed')
            self.assertEqual(encoded(observed), encoded(target['audit']))
            (run / 'result.json').write_bytes(encoded(record))
            with self.assertRaisesRegex(ValueError, 'case pattern/engine differs from frozen plan'):
                jtag.replay_audits(run)

    def test_self_consistent_plan_replacement_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.restored(Path(folder))
            record = jtag.read(run / 'result.json')
            plan_name = 'experiments/jtag_flex/plan.json'
            freeze_name = 'experiments/jtag_flex/plan.sha256'
            plan = jtag.read(run / 'source' / plan_name)
            plan['cases'][0] = copy.deepcopy(plan['cases'][1])
            plan_data = encoded(plan)
            (run / 'source' / plan_name).write_bytes(plan_data)
            (run / 'source' / freeze_name).write_text(digest(plan_data) + '\n')
            record['plan_sha256'] = digest(plan_data)
            for name in (plan_name, freeze_name):
                record['source_sha256'][name] = jtag.sha(run / 'source' / name)
            (run / 'source-manifest.json').write_bytes(encoded(record['source_sha256']))
            record['source_manifest_sha256'] = jtag.sha(run / 'source-manifest.json')
            (run / 'result.json').write_bytes(encoded(record))
            with self.assertRaisesRegex(ValueError, 'frozen plan differs'):
                jtag.replay_audits(run)

    def test_negative_controls_keep_their_fixed_identity_and_error(self):
        record = json.loads(self.files['primary/result.json'])
        plan = json.loads(self.files['primary/source/experiments/jtag_flex/plan.json'])
        for defect in ('duplicate', 'wrong-engine', 'wrong-error'):
            with self.subTest(defect=defect):
                altered = copy.deepcopy(record)
                controls = altered['negative_controls']
                if defect == 'duplicate':
                    controls[1] = copy.deepcopy(controls[0])
                elif defect == 'wrong-engine':
                    controls[0]['engine'] = 1
                else:
                    controls[0]['required_error'] = 'UART framing error'
                with self.assertRaises(ValueError):
                    jtag.expected_cases(plan, altered)


if __name__ == '__main__':
    unittest.main()
