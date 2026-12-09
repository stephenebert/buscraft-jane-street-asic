# SPDX-License-Identifier: Apache-2.0
"""The latency counterfactual cannot silently acquire other behavior changes."""
import ast
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from experiments.controller_latency.candidate_guard import (
    CandidateGuardError, check_candidate, validate_sources,
)


ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = 'demo/asic-bringup/continuous.py'
CANDIDATE = 'experiments/controller_latency/client.py'


class CandidateGuardTests(unittest.TestCase):
    def setUp(self):
        self.production = (ROOT / PRODUCTION).read_text()
        self.candidate = (ROOT / CANDIDATE).read_text()

    def test_current_candidate_has_only_the_intended_change(self):
        receipt = check_candidate(ROOT)
        self.assertEqual(receipt['status'], 'passed')
        self.assertEqual(set(receipt['sources']), {PRODUCTION, CANDIDATE})

    def test_historical_client_refuses_experimental_profile_before_board_io(self):
        # Compile only run(), avoiding the CLI module's sys.argv bootstrap.
        run = next(node for node in ast.parse(self.candidate).body
                   if isinstance(node, ast.FunctionDef) and node.name == 'run')
        touched = []
        def board(remote):
            touched.append(True)
            raise LookupError('reached default-profile board setup')
        namespace = {'DEFAULT': 'supported-20mhz-v1', 'ContinuousBoard': board}
        exec(compile(ast.Module(body=[run], type_ignores=[]), '<latency-client>', 'exec'), namespace)
        for payload in ({'clock_profile': 'experimental-40mhz-v1'},
                        {'frequency_hz': 40_000_000}, {'frequency_hz': 20_000_000.0}):
            with self.assertRaisesRegex(ValueError, 'supported 20 MHz'):
                namespace['run'](None, payload)
        self.assertEqual(touched, [])
        with self.assertRaisesRegex(LookupError, 'default-profile'):
            namespace['run'](None, {})
        self.assertEqual(touched, [True])

    def test_comments_and_quote_style_do_not_change_behavior(self):
        validate_sources(self.production + '\n# documentation\n',
                         self.candidate.replace("'manual'", '"manual"'))

    def test_production_behavior_change_requires_review(self):
        changed = self.production.replace('// self.clocks_per_us',
                                          '// (self.clocks_per_us + 1)')
        with self.assertRaisesRegex(CandidateGuardError, 'deployed _advance changed'):
            validate_sources(changed, self.candidate)

    def test_bounded_override_cannot_bypass_the_shared_clock_guard(self):
        changed = self.production.replace('class ContinuousLoader(ContinuousClockLoader):',
            'class ContinuousLoader(ContinuousClockLoader):\n    def _advance(self, clocks):\n        pass')
        with self.assertRaisesRegex(CandidateGuardError, 'inheritance changed'):
            validate_sources(changed, self.candidate)

    def test_candidate_extra_operation_is_rejected(self):
        changed = self.candidate.replace('        self._ownership()\n',
                                        '        self._ownership()\n        self.stop()\n', 1)
        with self.assertRaisesRegex(CandidateGuardError, 'change only the wait floor'):
            validate_sources(self.production, changed)

    def test_wrong_wait_floor_is_rejected(self):
        for floor in (0, 2, 3):
            with self.subTest(floor=floor):
                changed = self.candidate.replace('max(1, (clocks',
                                                  'max(%d, (clocks' % floor)
                with self.assertRaises(CandidateGuardError):
                    validate_sources(self.production, changed)

    def test_extra_candidate_override_is_rejected(self):
        changed = self.candidate.replace('\n\ndef run(remote, payload):',
                                        '\n    def _ownership(self):\n        pass\n'
                                        '\n\ndef run(remote, payload):')
        with self.assertRaisesRegex(CandidateGuardError, 'only override _advance'):
            validate_sources(self.production, changed)

    def test_matched_unreviewed_changes_are_also_rejected(self):
        with self.assertRaisesRegex(CandidateGuardError, 'deployed _advance changed'):
            validate_sources(self.production.replace('// self.clocks_per_us', '// (self.clocks_per_us + 1)'),
                             self.candidate.replace('// self.clocks_per_us', '// (self.clocks_per_us + 1)'))

    def test_extra_module_class_is_rejected(self):
        changed = self.candidate + '\nclass OtherController(ShorterWait):\n    pass\n'
        with self.assertRaisesRegex(CandidateGuardError, 'only module class'):
            validate_sources(self.production, changed)

    def test_guard_runs_before_output_creation_or_tools(self):
        from experiments.controller_latency import run
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'must-not-exist'
            arguments = ['run', '--output', str(output), '--runtime', sys.executable]
            with patch.object(sys, 'argv', arguments), patch.object(
                    run, 'check_candidate', side_effect=CandidateGuardError('rejected')):
                with self.assertRaisesRegex(CandidateGuardError, 'rejected'):
                    run.main()
            self.assertFalse(output.exists())

    def test_guard_survives_python_optimization(self):
        variants = (
            (self.production, self.candidate, True),
            (self.production.replace('// self.clocks_per_us', '// (self.clocks_per_us + 1)'), self.candidate, False),
            (self.production, self.candidate.replace('self._ownership()',
                                                   'self.stop()', 1), False),
            (self.production, self.candidate.replace('max(1,', 'max(2,'), False),
            (self.production, self.candidate +
             '\nclass OtherController(ShorterWait):\n    pass\n', False),
        )
        command = ('from pathlib import Path; import sys; '
                   'from experiments.controller_latency.candidate_guard import check_candidate; '
                   'check_candidate(Path(sys.argv[1]))')
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder)
            for name in (PRODUCTION, CANDIDATE):
                (fixture / name).parent.mkdir(parents=True, exist_ok=True)
            for index, (production, candidate, passes) in enumerate(variants):
                (fixture / PRODUCTION).write_text(production)
                (fixture / CANDIDATE).write_text(candidate)
                for flags in ([], ['-O'], ['-OO']):
                    with self.subTest(variant=index, flags=flags):
                        result = subprocess.run([sys.executable, *flags, '-c', command, str(fixture)],
                                                cwd=ROOT, capture_output=True, text=True, timeout=30)
                        self.assertEqual(result.returncode == 0, passes, result.stderr)
                        if not passes:
                            self.assertIn('CandidateGuardError', result.stderr)


if __name__ == '__main__':
    unittest.main()
