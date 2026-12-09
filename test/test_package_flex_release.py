# SPDX-License-Identifier: Apache-2.0
"""Release-boundary controls: stale runs, changed logs and unsafe archives fail."""
import hashlib
import json
from pathlib import Path
import stat
import tempfile
import unittest
import zipfile

from tools.package_flex_release import ROOT, bind_sources, load, sha, validate_release_checks, verify_archive
from tools.check_flex_submission import verify as submission_binding
from flex_submission_fixture import populate


class FlexReleaseBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def checks(self):
        with tempfile.TemporaryDirectory(prefix='historical-flex-package-') as historical:
            binding = submission_binding(populate(Path(historical)))
        self.hashes = {**binding['rtl_sha256'], 'src/config.json': binding['source_config_sha256'],
                       'info.yaml': binding['metadata_sha256'],
                       'demo/reviewer/runtime-manifest.json': sha(ROOT / 'demo/reviewer/runtime-manifest.json')}
        physical_preflight = load(ROOT / 'results/flexibility_evidence/flexibility-physical-05/preflight.json')
        models = {name.removeprefix('/assets/pdk/'): digest for name, digest in physical_preflight['resolved_file_sha256'].items() if '/verilog/' in name}
        routed = load(ROOT / 'results/flexibility_evidence/flexibility-routed-05/report.json')
        models.update({name.split('/pdk/', 1)[1]: digest for name, digest in routed['source_hashes'].items() if '/pdk/' in name and '/verilog/' in name})
        physical = dict(netlist_sha256=load(ROOT / 'results/flexibility_prototype.json')['physical']['final_export_netlist_sha256'], cell_model_sha256=models)
        environment = dict(image_id='sha256:' + '0'*64, execution_network='none', source_readonly=True,
                           endpoint='unix:///fixture-only', runtime_manifest_sha256=self.hashes['demo/reviewer/runtime-manifest.json'])
        (self.root / 'image-inspect.json').write_text(json.dumps([dict(Id=environment['image_id'], Os='linux', Architecture='arm64')]))
        (self.root / 'physical-binding.json').write_text(json.dumps(physical))
        rows, artifacts = [], {}
        for name in ('runtime-preflight', 'promoted-source-binding', 'official-rtl', 'official-gates'):
            filename = name + '.log'
            data = (json.dumps(binding) if name == 'promoted-source-binding' else
                    json.dumps(dict(runtime_manifest_sha256=environment['runtime_manifest_sha256'])) if name == 'runtime-preflight'
                    else 'passed ' + name).encode()
            (self.root / filename).write_bytes(data)
            digest = hashlib.sha256(data).hexdigest(); artifacts[filename] = digest
            row = dict(name=name, command=['fixture-only', name], returncode=0, log=filename, log_sha256=digest)
            if name.startswith('official-'):
                kind = name.removeprefix('official-'); (self.root / kind).mkdir()
                tests = ['both_engines_reach_upper_half_and_final_word', 'stopped_clock_reset_invalidates_both_programs',
                         'peer_loading_pause_and_fault_do_not_change_running_trace']
                xml = self.root / kind / 'results.xml'
                xml.write_text('<testsuite>' + ''.join('<testcase classname="test_flex_submission" name="'+test+'"/>' for test in tests) + '</testsuite>')
                row.update(results_xml=kind+'/results.xml', results_xml_sha256=sha(xml), tests=tests)
                row['command'] = ['make','-f','/work/test/Makefile','PROJECT_ROOT=/work','SIM_BUILD=/checks/'+kind+'/sim_build',
                                  'COCOTB_RESULTS_FILE=/checks/'+kind+'/results.xml','CMD=/opt/oss-cad-suite/bin/iverilog',
                                  'ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
                if kind == 'gates':
                    row['command'] += ['GATES=yes','NETLIST=/physical/final/nl/tt_um_stephen_ebert_flex.nl.v','PDK_ROOT=/pdk']
            rows.append(row)
        artifacts = {path.relative_to(self.root).as_posix(): sha(path) for path in self.root.rglob('*') if path.is_file()}
        report = dict(schema='flex-release-checks-v1', status='passed', source_commit='test-commit',
                      source_tree='test-tree', source_sha256=self.hashes, sources_unchanged=True,
                      environment=environment, physical_binding=physical, checks=rows, artifacts=artifacts)
        self.write_report(report)
        return report

    def write_report(self, report):
        (self.root / 'report.json').write_text(json.dumps(report))

    def validate(self):
        return validate_release_checks(self.root, 'test-commit', 'test-tree', self.hashes)

    def test_wrong_xml_names_rejected_despite_fresh_hashes(self):
        report = self.checks(); path = self.root / 'rtl/results.xml'
        path.write_text(path.read_text().replace('stopped_clock_reset_invalidates_both_programs', 'unrelated_test'))
        report['artifacts']['rtl/results.xml'] = sha(path)
        report['checks'][2]['results_xml_sha256'] = sha(path)
        self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'raw XML'):
            self.validate()

    def test_skipped_xml_rejected_despite_zero_exit(self):
        report = self.checks(); path = self.root / 'gates/results.xml'
        path.write_text(path.read_text().replace('/>', '><skipped/></testcase>', 1))
        report['artifacts']['gates/results.xml'] = sha(path)
        report['checks'][3]['results_xml_sha256'] = sha(path)
        self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'raw XML'):
            self.validate()

    def test_wrong_gate_netlist_command_rejected(self):
        report = self.checks()
        report['checks'][3]['command'][-2] = 'NETLIST=/physical/another.v'
        self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'compile command'):
            self.validate()

    def test_matching_release_checks(self):
        self.checks()
        self.assertEqual(self.validate()['status'], 'passed')

    def test_stale_source_revision_rejected(self):
        report = self.checks(); report['source_commit'] = 'earlier-release'; self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'source or status'):
            self.validate()

    def test_changed_log_rejected(self):
        self.checks(); (self.root / 'official-gates.log').write_text('changed observations')
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            self.validate()

    def test_omitted_required_check_rejected(self):
        report = self.checks(); report['checks'].pop(); self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'missing or duplicated'):
            self.validate()

    def test_failed_check_rejected_even_with_passed_summary(self):
        report = self.checks(); report['checks'][0]['returncode'] = 1; self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'Release check failed'):
            self.validate()

    def test_unlisted_evidence_rejected(self):
        self.checks(); (self.root / 'unlisted.log').write_text('unbound')
        with self.assertRaisesRegex(ValueError, 'inventory differs'):
            self.validate()

    def test_wrong_child_source_rejected(self):
        with self.assertRaisesRegex(ValueError, 'source differs'):
            bind_sources({'/work/src/flex_top.v': 'old'}, {'src/flex_top.v': 'new'})

    def archive(self, name='item.txt', data=b'original', mode=stat.S_IFREG | 0o644, manifest_data=None):
        archive = self.root / 'packet.zip'
        record = dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), mode=0o644)
        manifest = dict(schema='flex-release-files-v1', source_commit='fixture-only', files={name: record})
        if manifest_data is not None:
            manifest['files'][name]['sha256'] = hashlib.sha256(manifest_data).hexdigest()
        with zipfile.ZipFile(archive, 'x') as zipped:
            for filename, content, attributes in [(name, data, mode), ('MANIFEST.json', json.dumps(manifest).encode(), stat.S_IFREG | 0o644)]:
                info = zipfile.ZipInfo(filename); info.external_attr = attributes << 16
                zipped.writestr(info, content)
        return archive

    def test_unsafe_archive_path_rejected_before_extraction(self):
        archive = self.archive(name='../escape.txt')
        with self.assertRaisesRegex(ValueError, 'Unsafe member'):
            verify_archive(archive, self.root / 'restore')
        self.assertFalse((self.root / 'restore').exists())
        self.assertFalse((self.root.parent / 'escape.txt').exists())

    def test_archive_link_rejected_before_extraction(self):
        archive = self.archive(data=b'/etc/passwd', mode=stat.S_IFLNK | 0o644)
        with self.assertRaisesRegex(ValueError, 'Nonregular ZIP entry'):
            verify_archive(archive, self.root / 'restore')
        self.assertFalse((self.root / 'restore').exists())

    def test_archive_changed_bytes_rejected_before_extraction(self):
        archive = self.archive(manifest_data=b'promised')
        with self.assertRaisesRegex(ValueError, 'bytes or mode differ'):
            verify_archive(archive, self.root / 'restore')
        self.assertFalse((self.root / 'restore').exists())

    def test_archive_changed_executable_mode_rejected(self):
        archive = self.archive(mode=stat.S_IFREG | 0o755)
        with self.assertRaisesRegex(ValueError, 'bytes or mode differ'):
            verify_archive(archive, self.root / 'restore')
        self.assertFalse((self.root / 'restore').exists())


if __name__ == '__main__':
    unittest.main()
