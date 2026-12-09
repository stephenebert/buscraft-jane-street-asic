# SPDX-License-Identifier: Apache-2.0
"""Identity rejection controls using real retained routing qualification files.

Temporary copies are mutated; no physical flow or simulation runs and no
retained receipt is rewritten. A self-consistent new manifest cannot silently
replace the pinned qualification.
"""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tools import check_routing_submission as binding
from tools import check_routing_evidence as evidence
from frozen_routing_fixture import copy_frozen_routing

ROOT = Path(__file__).resolve().parents[1]


class RoutingSubmissionBinding(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='routing-submission-binding-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        copy_frozen_routing(self.root)

    def verify(self):
        return binding.verify(self.root)

    def test_current_40mhz_build_cannot_pass_as_historical_20mhz(self):
        with self.assertRaisesRegex(ValueError, 'qualified RTL'):
            binding.verify(ROOT)

    def rewrite(self, name, mutate):
        path = self.root / name
        before = path.read_bytes()
        value = json.loads(before)
        mutate(value)
        path.write_text(json.dumps(value))
        return before

    def test_exact_routing_candidate_and_retained_qualification_pass(self):
        result = self.verify()
        self.assertEqual((result['status'], result['hardware_profile']), ('passed', 'flex-v3'))
        self.assertEqual(result['schema'], 'routing-submission-binding-v1')
        self.assertEqual(result['physical_manifest_sha256'], evidence.MANIFEST_SHA)
        self.assertEqual(result['qualification_sha256'], evidence.QUALIFICATION_SHA)
        self.assertIs(result['physical_flow_rerun'], False)
        expected = {'src/' + name: digest for name, digest in binding.RTL.items()}
        expected.update({'experiments/pin_routing/rtl/' + name: binding.RTL[name]
                         for name in ('flex_top.v', 'flex_loader.v')})
        self.assertEqual(result['rtl_sha256'], expected)
        self.assertEqual(result['metadata_sha256'], binding.sha(self.root / 'info.yaml'))
        self.assertEqual(result['source_config_sha256'], binding.sha(self.root / 'src/config.json'))

    def test_promoted_and_frozen_routing_source_changes_are_rejected(self):
        paths = ['src/' + name for name in binding.RTL]
        paths += ['experiments/pin_routing/rtl/' + name for name in ('flex_top.v', 'flex_loader.v')]
        for name in paths:
            path = self.root / name
            before = path.read_bytes()
            path.write_bytes(before + b'\n// changed circuit source\n')
            with self.subTest(source=name), self.assertRaisesRegex(ValueError, 'qualified RTL'):
                self.verify()
            path.write_bytes(before)

    def test_fixed_bank_sources_cannot_be_rebranded_as_routing(self):
        for name in ('flex_top.v', 'flex_loader.v'):
            shutil.copyfile(ROOT / 'experiments/flexibility/rtl' / name, self.root / 'src' / name)
        with self.assertRaisesRegex(ValueError, 'qualified RTL'):
            self.verify()

    def test_missing_or_linked_submission_source_is_rejected(self):
        path = self.root / 'src/flex_top.v'
        original = path.read_bytes()
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing or linked input'):
            self.verify()
        path.symlink_to(self.root / 'experiments/pin_routing/rtl/flex_top.v')
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, 'Missing or linked input'):
            self.verify()

    def test_changed_or_added_physical_setting_is_rejected(self):
        for delta in ({'CLOCK_PERIOD': 100}, {'CTS_DISTANCE_BETWEEN_BUFFERS': 0},
                      {'GRT_RESIZER_HOLD_SLACK_MARGIN': 0.05},
                      {'DESIGN_NAME': 'tt_um_stephen_ebert_protocol'}):
            before = self.rewrite('src/config.json', lambda value: value.update(delta))
            with self.subTest(delta=delta), self.assertRaisesRegex(ValueError, 'Physical settings'):
                self.verify()
            (self.root / 'src/config.json').write_bytes(before)

    def test_wrong_clock_capacity_top_or_source_inventory_is_rejected(self):
        for key, value in (('language', 'SystemVerilog'), ('clock_hz', 40000000),
                           ('tiles', '8x4'), ('top_module', 'tt_um_stephen_ebert_protocol'),
                           ('source_files', ['flex_core.v', 'flex_top.v']),
                           ('source_files', ['flex_top.v', 'flex_loader.v', 'flex_core.v'])):
            before = self.rewrite('info.yaml', lambda data: data['project'].update({key: value}))
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, 'metadata changed'):
                self.verify()
            (self.root / 'info.yaml').write_bytes(before)

    def test_fixed_bank_or_incorrect_host_pinout_is_rejected(self):
        for pin, label in (('uio[0]', 'ENGINE0_P0'), ('uio[7]', 'ENGINE1_P3'),
                           ('ui[3]', 'UNUSED'), ('uo[7]', 'READ_DATA3')):
            before = self.rewrite('info.yaml', lambda data: data['pinout'].update({pin: label}))
            with self.subTest(pin=pin), self.assertRaisesRegex(ValueError, 'Pinout'):
                self.verify()
            (self.root / 'info.yaml').write_bytes(before)
        before = self.rewrite('info.yaml', lambda data: data.update(yaml_version=5))
        with self.assertRaisesRegex(ValueError, 'Pinout'):
            self.verify()
        (self.root / 'info.yaml').write_bytes(before)

    def test_unqualified_analog_or_voltage_declaration_is_rejected(self):
        for key, value in (('analog_pins', 1), ('uses_3v3', True)):
            before = self.rewrite('info.yaml', lambda data: data['project'].update({key: value}))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'analog/voltage'):
                self.verify()
            (self.root / 'info.yaml').write_bytes(before)

    def test_changed_raw_physical_receipt_or_compressed_timing_is_rejected(self):
        manifest = json.loads((self.root / evidence.BASE / 'manifest.json').read_text())
        files = [row['copy'] for row in manifest['files']]
        selected = [next(name for name in files if name.endswith('/final/metrics.json')),
                    next(name for name in files if name.endswith('/sta.log.gz')),
                    next(name for name in files if name.endswith('/results.xml'))]
        for name in selected:
            path = self.root / name
            before = path.read_bytes()
            path.write_bytes(before + b'\n')
            with self.subTest(receipt=name), self.assertRaisesRegex(ValueError, 'Evidence changed'):
                self.verify()
            path.write_bytes(before)

    def test_self_consistent_manifest_rewrite_cannot_replace_qualification(self):
        name = evidence.BASE + '/manifest.json'
        manifest = json.loads((self.root / name).read_text())
        row = manifest['files'][0]
        path = self.root / row['copy']
        path.write_bytes(path.read_bytes() + b'\n')
        row.update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size)
        (self.root / name).write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'Evidence changed: .*manifest.json'):
            self.verify()

    def test_missing_or_linked_physical_receipt_is_rejected(self):
        manifest = json.loads((self.root / evidence.BASE / 'manifest.json').read_text())
        name = manifest['files'][0]['copy']
        path = self.root / name
        before = path.read_bytes()
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing or linked evidence'):
            self.verify()
        target = self.root / 'same-bytes.dat'
        target.write_bytes(before)
        path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'Missing or linked evidence'):
            self.verify()

    def test_qualification_status_cannot_be_rewritten(self):
        self.rewrite(evidence.QUALIFICATION, lambda value: value.update(status='failed'))
        with self.assertRaisesRegex(ValueError, 'Evidence changed: .*physical_qualification.json'):
            self.verify()

    def test_duplicate_json_keys_are_rejected(self):
        path = self.root / 'info.yaml'
        path.write_text(path.read_text().replace('"yaml_version": 6', '"yaml_version": 6, "yaml_version": 6'))
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            self.verify()

    def test_commented_unpinned_duplicated_workflow_actions_are_rejected(self):
        path = self.root / '.github/workflows/gds.yaml'
        before = path.read_text()
        action = 'uses: TinyTapeout/tt-gds-action/gl_test@' + binding.ACTION_REVISION
        variants = [before.replace(action, '# '+action),
                    before.replace(action, action.replace(binding.ACTION_REVISION, 'main')),
                    before + '\n'+action+'\n']
        for text in variants:
            path.write_text(text)
            with self.subTest(variant=text[-90:]), self.assertRaisesRegex(ValueError, 'workflow action'):
                self.verify()
        path.write_text(before.replace('tools-ref: '+binding.TT_REVISION,
                                       '# tools-ref: '+binding.TT_REVISION, 1))
        with self.assertRaisesRegex(ValueError, 'Workflow tool pin'):
            self.verify()


if __name__ == '__main__':
    unittest.main()
