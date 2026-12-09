# SPDX-License-Identifier: Apache-2.0
"""Evidence requirements survive optimization; assertion-based runners refuse it."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_supplement_evidence_guards import (
    ROOT, archived_files, encoded, spi_fixture,
)


MODES = (
    ('normal', (), None),
    ('-O', ('-O',), None),
    ('-OO', ('-OO',), None),
    ('PYTHONOPTIMIZE=1', (), '1'),
    ('PYTHONOPTIMIZE=2', (), '2'),
)
BRINGUP = ROOT / 'demo/mcp23017-bringup/run_rtl.py'


def python(mode, *arguments):
    _, flags, optimize = mode
    env = os.environ.copy()
    env.pop('PYTHONOPTIMIZE', None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    if optimize is not None:
        env['PYTHONOPTIMIZE'] = optimize
    return subprocess.run([sys.executable, *flags, *map(str, arguments)],
                          cwd=ROOT, env=env, capture_output=True, text=True,
                          timeout=60)


def audit(mode, root):
    # Import the current checker, but give it only the temporary evidence tree.
    command = ('import sys; from pathlib import Path; '
               'from experiments.spi_recovery import check_evidence as checker; '
               'checker.ROOT = Path(sys.argv.pop()); '
               'raise SystemExit(checker.main())')
    result = python(mode, '-c', command, root)
    return result, json.loads(result.stdout)


class OptimizedSpiEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = archived_files('spi_recovery_evidence.tar.gz')
        cls.report = json.loads(cls.files['full/report.json'])

    def test_retained_observations_have_identical_verdicts_in_all_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            spi_fixture(root, self.files, self.report)
            expected = None
            for mode in MODES:
                with self.subTest(mode=mode[0]):
                    process, observed = audit(mode, root)
                    self.assertEqual(process.returncode, 0, process.stderr)
                    self.assertEqual(observed['status'], 'passed')
                    self.assertEqual(observed['negative_controls_rejected'], 2)
                    self.assertEqual(observed['raw_runs_reaudited'], 47)
                    self.assertEqual(observed['uart_pairs_reaudited'], 8)
                    if expected is None:
                        expected = observed
                    self.assertEqual(observed, expected)

    def test_wrong_archive_digest_is_rejected_in_all_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            spi_fixture(root, self.files, self.report)
            path = root / 'results/spi_recovery.json'
            summary = json.loads(path.read_text())
            summary['evidence']['sha256'] = '0' * 64
            path.write_bytes(encoded(summary))
            for mode in MODES:
                with self.subTest(mode=mode[0]):
                    process, observed = audit(mode, root)
                    self.assertEqual(process.returncode, 1)
                    self.assertEqual(observed['status'], 'failed')
                    self.assertEqual(observed['failure'], 'archive hash differs')

    def test_captured_source_mismatch_is_rejected_in_all_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            files = dict(self.files)
            files['full/source/tools/protocol_program.py'] += b'\n# altered\n'
            # Rebuild outer hashes; the captured report's source binding must
            # still reject this mismatch before importing historical helpers.
            spi_fixture(root, files, self.report)
            for mode in MODES:
                with self.subTest(mode=mode[0]):
                    process, observed = audit(mode, root)
                    self.assertEqual(process.returncode, 1)
                    self.assertEqual(observed['status'], 'failed')
                    self.assertEqual(observed['failure'],
                                     'captured source differs: tools/protocol_program.py')

    def test_archive_cannot_write_outside_restoration_directory_in_any_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            outside = root / 'must-not-be-written'
            files = dict(self.files)
            files[str(outside)] = b'outside restoration directory\n'
            # Member, manifest and outer hashes agree: only the path check
            # prevents this member from writing beyond the extraction root.
            spi_fixture(root, files, self.report)
            for mode in MODES:
                with self.subTest(mode=mode[0]):
                    process, observed = audit(mode, root)
                    self.assertEqual(process.returncode, 1)
                    self.assertEqual(observed['status'], 'failed')
                    self.assertEqual(observed['failure'], 'unsafe member')
                    self.assertFalse(outside.exists())

    def test_self_consistent_passing_controls_are_rejected_with_optimization(self):
        accepted = next(run for run in self.report['simulations']
                        if run['name'] == 'accepted-e0-p1')
        # Cover both ways Python disables assertions, using real successful
        # observations and updated archive hashes rather than mocking audits.
        for name in ('baseline-abort-control', 'no_cs_checks-abort-control'):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                files = dict(self.files)
                report = copy.deepcopy(self.report)
                control = next(run for run in report['simulations'] if run['name'] == name)
                control['audit'] = copy.deepcopy(accepted['audit'])
                for leaf in ('trace.csv', 'meta.json', 'schedule.json', 'audit.json'):
                    files[f'full/{name}/{leaf}'] = files[f'full/accepted-e0-p1/{leaf}']
                spi_fixture(root, files, report)
                for mode in (MODES[1], MODES[3]):
                    with self.subTest(control=name, mode=mode[0]):
                        process, observed = audit(mode, root)
                        self.assertEqual(process.returncode, 1)
                        self.assertEqual(observed['status'], 'failed')
                        self.assertEqual(observed['failure'], 'negative control passed: ' + name)


class BringupOptimizationGuard(unittest.TestCase):
    def test_normal_help_remains_available(self):
        result = python(MODES[0], BRINGUP, '--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--preparation', result.stdout)

    def test_optimization_fails_before_creating_output_or_launching_tools(self):
        for mode in MODES[1:]:
            with self.subTest(mode=mode[0]), tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / 'must-not-be-created'
                result = python(mode, BRINGUP, '--output', output, '--preparation')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Python optimization is forbidden', result.stderr)
                self.assertFalse(output.exists())
                self.assertEqual(list(Path(folder).iterdir()), [])


if __name__ == '__main__':
    unittest.main()
