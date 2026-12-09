# SPDX-License-Identifier: Apache-2.0
"""Historical routed evidence tolerates visible helper drift, never circuit drift."""
import copy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from experiments.spi_recovery import check_routed_evidence as checker

ROOT = Path(__file__).resolve().parents[1]


class RoutedSourceBinding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retained = tempfile.TemporaryDirectory(prefix='spi-routed-test-')
        cls.addClassCleanup(cls.retained.cleanup)
        cls.summary = checker.read(ROOT / 'results/spi_recovery_routed.json')
        archive = ROOT / 'results' / cls.summary['evidence']['archive']
        assert checker.sha(archive) == cls.summary['evidence']['sha256']
        checker.restore(archive, Path(cls.retained.name).resolve())
        cls.original = Path(cls.retained.name) / 'full'
        cls.report = checker.read(cls.original / 'report.json')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.full, self.current = root / 'full', root / 'current'
        shutil.copytree(self.original / 'source', self.full / 'source')
        shutil.copytree(self.original / 'physical', self.full / 'physical')
        shutil.copytree(self.original / 'source', self.current)
        for kind in ('rtl', 'gates'):
            (self.full / kind).mkdir()
            shutil.copyfile(self.original / kind / 'compile.log', self.full / kind / 'compile.log')

    def binding(self, report=None, summary=None):
        with patch.object(checker, 'ROOT', self.current):
            return checker.verify_binding(self.full, report or self.report, summary or self.summary)

    def test_original_binding_still_checks_all_models(self):
        _, count, differences = self.binding()
        self.assertEqual(count, len(self.report['physical_binding']['cell_model_sha256']))
        self.assertEqual(differences, {})

    def test_current_helper_drift_is_visible_and_not_executed(self):
        name = 'tools/protocol_program.py'
        path = self.current / name
        path.write_text('raise RuntimeError("current helper must not execute")\n')
        _, _, differences = self.binding()
        self.assertEqual(differences, {
            name: dict(captured_sha256=self.report['source_files'][name]['sha256'],
                       current_sha256=checker.sha(path))})

    def test_changed_captured_helper_is_rejected(self):
        path = self.full / 'source/tools/protocol_program.py'
        path.write_bytes(path.read_bytes() + b'\n# modified captured helper\n')
        with self.assertRaisesRegex(ValueError, 'captured source differs'):
            self.binding()

    def test_changed_current_production_rtl_is_rejected(self):
        path = self.current / 'src/flex_core.v'
        path.write_bytes(path.read_bytes() + b'\n// modified current RTL\n')
        with self.assertRaisesRegex(ValueError, 'current production RTL differs'):
            self.binding()

    def test_captured_rtl_cannot_rebind_its_own_digest(self):
        name = 'src/flex_core.v'
        path = self.full / 'source' / name
        path.write_bytes(path.read_bytes() + b'\n// modified captured RTL\n')
        report, summary = copy.deepcopy(self.report), copy.deepcopy(self.summary)
        report['source_files'][name]['sha256'] = checker.sha(path)
        summary['source_files'] = copy.deepcopy(report['source_files'])
        with self.assertRaisesRegex(ValueError, 'captured baseline RTL differs'):
            self.binding(report, summary)

    def test_qualified_netlist_and_cell_models_remain_strict(self):
        for defect in ('netlist', 'cell-model'):
            with self.subTest(defect=defect):
                path = (self.full / 'physical' / (checker.TOP + '.nl.v') if defect == 'netlist'
                        else self.full / 'physical/pdk' /
                        next(iter(self.report['physical_binding']['cell_model_sha256'])))
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b'\n// modified physical input\n')
                    with self.assertRaisesRegex(ValueError, 'qualified netlist|functional model set/hash differs'):
                        self.binding()
                finally:
                    path.write_bytes(original)


if __name__ == '__main__':
    unittest.main()
