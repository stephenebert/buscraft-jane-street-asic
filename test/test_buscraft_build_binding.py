# SPDX-License-Identifier: Apache-2.0
"""Reject stale production inputs and changed 40 MHz qualification identities."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tools import check_build3 as binding

BUILD3 = Path(__file__).resolve().parents[1] / "hardware/build3"

ROOT = Path(__file__).resolve().parents[1]


class BuscraftBuildBinding(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='buscraft40-binding-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        reference = binding.read(ROOT / binding.REFERENCE)
        paths = {binding.REFERENCE, 'info.yaml', 'src/config.json', '.github/workflows/gds.yaml',
                 reference['physical_record']['path'], reference['physical_manifest']['path']}
        paths |= {'src/' + name for name in binding.RTL}
        for name in paths:
            destination = self.root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            fixture = BUILD3 / name
            shutil.copyfile(fixture if fixture.is_file() else ROOT / name, destination)

    def verify(self):
        return binding.verify(self.root)

    def mutate_json(self, name, change):
        path = self.root / name
        old = path.read_bytes()
        data = json.loads(old)
        change(data)
        path.write_text(json.dumps(data))
        return old

    def test_exact_production_inputs_match_qualified_40mhz_build(self):
        result = self.verify()
        self.assertEqual(result['schema'], 'buscraft40-build-binding-v1')
        self.assertEqual((result['status'], result['clock_hz'], result['instruction_set']),
                         ('passed', 40_000_000, 'byte-ops-v1'))
        self.assertEqual(result['rtl_sha256'], {'src/' + k: v for k, v in binding.RTL.items()})
        self.assertFalse(result['physical_flow_rerun'])

    def test_old_or_changed_core_cannot_inherit_new_qualification(self):
        target = self.root / 'src/flex_core.v'
        for source in (ROOT / 'experiments/flexibility/rtl/flex_core.v',):
            shutil.copyfile(source, target)
            with self.assertRaisesRegex(ValueError, 'qualified RTL'):
                self.verify()
        shutil.copyfile(BUILD3 / 'src/flex_core.v', target)
        target.write_bytes(target.read_bytes() + b'\n// changed\n')
        with self.assertRaisesRegex(ValueError, 'qualified RTL'):
            self.verify()

    def test_all_sources_must_be_present_regular_files(self):
        target = self.root / 'src/flex_top.v'
        original = target.read_bytes(); target.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing or linked input'):
            self.verify()
        other = self.root / 'copy.v'; other.write_bytes(original); target.symlink_to(other)
        with self.assertRaisesRegex(ValueError, 'Missing or linked input'):
            self.verify()

    def test_50ns_weaker_io_or_optimizer_settings_reject(self):
        for change in ({'CLOCK_PERIOD': 50}, {'IO_DELAY_CONSTRAINT': 20},
                       {'PL_RESIZER_SETUP_SLACK_MARGIN': 1}, {'GRT_RESIZER_SETUP_SLACK_MARGIN': 1},
                       {'DESIGN_NAME': binding.TOP}, {'GRT_RESIZER_HOLD_SLACK_MARGIN': 0}):
            old = self.mutate_json('src/config.json', lambda obj: obj.update(change))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'Physical settings'):
                self.verify()
            (self.root / 'src/config.json').write_bytes(old)

    def test_wrong_frequency_geometry_sources_or_pinout_reject(self):
        for key, value in (('clock_hz', 20_000_000), ('tiles', '8x4'), ('language', 'SystemVerilog'),
                           ('top_module', 'wrong'), ('source_files', ['flex_core.v'])):
            old = self.mutate_json('info.yaml', lambda obj: obj['project'].update({key: value}))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'metadata changed'):
                self.verify()
            (self.root / 'info.yaml').write_bytes(old)
        self.mutate_json('info.yaml', lambda obj: obj['pinout'].update({'ui[3]': 'UNUSED'}))
        with self.assertRaisesRegex(ValueError, 'Pinout'):
            self.verify()

    def test_unqualified_voltage_or_analog_declarations_reject(self):
        for key in ('analog_pins', 'uses_3v3'):
            old = self.mutate_json('info.yaml', lambda obj: obj['project'].update({key: 1}))
            with self.assertRaisesRegex(ValueError, 'analog/voltage'):
                self.verify()
            (self.root / 'info.yaml').write_bytes(old)

    def test_qualification_and_self_consistent_reference_rewrites_reject(self):
        reference = binding.read(self.root / binding.REFERENCE)
        for role in ('physical_record', 'physical_manifest'):
            name = reference[role]['path']
            old = (self.root / name).read_bytes()
            (self.root / name).write_bytes(old + b'\n')
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, 'qualification changed'):
                self.verify()
            reference[role]['sha256'] = binding.sha(self.root / name)
            ref_old = (self.root / binding.REFERENCE).read_bytes()
            (self.root / binding.REFERENCE).write_text(json.dumps(reference))
            with self.assertRaisesRegex(ValueError, 'build reference changed'):
                self.verify()
            (self.root / binding.REFERENCE).write_bytes(ref_old)
            (self.root / name).write_bytes(old)

    def test_duplicate_keys_and_removed_build_guard_reject(self):
        path = self.root / 'info.yaml'
        old = path.read_bytes()
        path.write_text(path.read_text().replace('"yaml_version": 6', '"yaml_version": 6, "yaml_version": 6'))
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            self.verify()
        path.write_bytes(old)
        workflow = self.root / '.github/workflows/gds.yaml'
        workflow.write_text(workflow.read_text().replace('run: python3 tools/check_buscraft_build.py',
                                                        '# run: python3 tools/check_buscraft_build.py'))
        with self.assertRaisesRegex(ValueError, 'build identity guard'):
            self.verify()

    def test_unpinned_or_duplicate_workflow_action_rejects(self):
        path = self.root / '.github/workflows/gds.yaml'; old = path.read_text()
        action = 'uses: TinyTapeout/tt-gds-action/gl_test@' + binding.ACTION_REVISION
        for text in (old.replace(action, action.replace(binding.ACTION_REVISION, 'main')), old + '\n' + action):
            path.write_text(text)
            with self.assertRaisesRegex(ValueError, 'workflow action'):
                self.verify()


if __name__ == '__main__':
    unittest.main()
