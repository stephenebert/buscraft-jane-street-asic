# SPDX-License-Identifier: Apache-2.0
"""Reject mismatches between submission files and the frozen qualification.

Uses real qualified inputs in isolated temporary copies; no simulation or
physical flow runs and no recorded results are rewritten.
"""
import json
from pathlib import Path
import tempfile
import unittest

from tools import check_flex_submission as binding
from flex_submission_fixture import populate

ROOT = Path(__file__).resolve().parents[1]


class SubmissionBinding(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='flex-submission-binding-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        populate(self.root)

    def verify(self):
        return binding.verify(self.root)

    def change_json(self, name, mutate):
        path = self.root / name
        original = path.read_bytes()
        data = json.loads(original)
        mutate(data)
        path.write_text(json.dumps(data))
        return original

    def test_qualified_submission_passes_without_claiming_fresh_layout(self):
        result = self.verify()
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['top_module'], 'tt_um_stephen_ebert_flex')
        self.assertEqual(result['retained_physical_files'], 59)
        self.assertIs(result['physical_flow_rerun'], False)

    def test_changed_submission_or_experiment_rtl_is_rejected(self):
        for directory in ('src', 'experiments/flexibility/rtl'):
            for name in binding.RTL:
                path = self.root / directory / name
                original = path.read_bytes()
                path.write_bytes(original + b'\n// different source\n')
                with self.subTest(path=str(path)), self.assertRaisesRegex(ValueError, 'qualified RTL'):
                    self.verify()
                path.write_bytes(original)

    def test_changed_physical_config_or_added_override_is_rejected(self):
        for change in ({'CLOCK_PERIOD': 100}, {'CTS_DISTANCE_BETWEEN_BUFFERS': 0},
                       {'GRT_RESIZER_HOLD_SLACK_MARGIN': 0.05},
                       {'DESIGN_NAME': 'tt_um_stephen_ebert_protocol'}):
            original = self.change_json('src/config.json', lambda d: d.update(change))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'physical settings'):
                self.verify()
            (self.root / 'src/config.json').write_bytes(original)

    def test_wrong_top_capacity_clock_or_pin_bank_is_rejected(self):
        for key, value in (('top_module', 'tt_um_stephen_ebert_protocol'),
                           ('clock_hz', 40000000), ('tiles', '8x4'),
                           ('source_files', ['programmable_output.v', 'project.v'])):
            original = self.change_json('info.yaml', lambda d: d['project'].update({key: value}))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'metadata changed'):
                self.verify()
            (self.root / 'info.yaml').write_bytes(original)
        original = self.change_json('info.yaml', lambda d: d['pinout'].update({'uio[0]': 'ENGINE1_P0'}))
        with self.assertRaisesRegex(ValueError, 'pinout'):
            self.verify()
        (self.root / 'info.yaml').write_bytes(original)

    def test_changed_frozen_evidence_is_rejected(self):
        path = self.root / binding.QUALIFIED / 'flow/candidate/final/metrics.json'
        path.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'physical evidence changed'):
            self.verify()

    def test_commented_or_unpinned_or_duplicated_actions_are_rejected(self):
        path = self.root / '.github/workflows/gds.yaml'
        original = path.read_text()
        action = 'uses: TinyTapeout/tt-gds-action/gl_test@' + binding.ACTION_REVISION
        replacements = [original.replace(action, '# ' + action),
                        original.replace(action, action.replace(binding.ACTION_REVISION, 'main')),
                        original + '\n' + action + '\n']
        for replacement in replacements:
            path.write_text(replacement)
            with self.subTest(workflow=replacement[-90:]), self.assertRaisesRegex(ValueError, 'active physical workflow action'):
                self.verify()
        path.write_text(original)
        path.write_text(original.replace('tools-ref: ' + binding.TT_REVISION,
                                         '# tools-ref: ' + binding.TT_REVISION, 1))
        with self.assertRaisesRegex(ValueError, 'active workflow pin'):
            self.verify()

    def test_duplicate_metadata_keys_are_rejected(self):
        path = self.root / 'info.yaml'
        path.write_text(path.read_text().replace('"yaml_version": 6', '"yaml_version": 6, "yaml_version": 6'))
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            self.verify()


if __name__ == '__main__':
    unittest.main()
