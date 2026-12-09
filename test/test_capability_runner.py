"""Aggregate control-flow checks only; subprocesses and result checks are mocked."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / 'demo/capability/run.py'


class CapabilityRunnerControlFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('capability_runner_under_test', RUNNER)
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)

    def exercise(self, formal_status, source_changes=False):
        """Supply valid child-result shapes, then exercise the real final branches."""
        (ROOT / 'build').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='capability-control-flow-', dir=ROOT/'build') as temp:
            output = Path(temp) / 'run'
            flags = {'changed': False}
            observed = {('early_compare', 165, 8, 32): {}, ('wait9_repair', 165, 8, 32): {}}
            positive = {('early_compare', c, p, o): {'violations': []}
                        for c in range(256) for p in (0, 1, 8, 15) for o in (32, 47)}
            shifted = {('early_compare', 165, p, o): {'waveform_ok': False, 'violations': ['waveform']}
                       for p in (0, 1, 8, 15) for o in (32, 47)}

            def fake_call(script, arguments, directory, label, expect_success=True):
                if label in ('shifted', 'proof'):
                    (directory / label).mkdir()
                    status = 'waveform_error' if label == 'shifted' else formal_status
                    (directory / label / 'report.json').write_text(json.dumps({'status': status}))
                    if label == 'proof':
                        flags['changed'] = source_changes
                    return {'exit_code': 1 if status == 'error' else 2}
                return {'exit_code': 0}

            def fake_records(path):
                return {'model': {}, 'rtl': observed, 'positive': positive,
                        'shifted': shifted}[path.parent.name]

            real_sha = self.runner.sha

            def fake_sha(path):
                value = real_sha(path)
                if flags['changed'] and path.resolve() == RUNNER:
                    return ('0' if value[0] != '0' else '1') + value[1:]
                return value

            groups = {'wait9_repair': {'passed': 2048}, 'mutated_write': {'passed': 2040}}
            returned, failure = None, None
            with patch.object(self.runner, 'call', side_effect=fake_call), \
                 patch.object(self.runner, 'records', side_effect=fake_records), \
                 patch.object(self.runner, 'compare'), \
                 patch.object(self.runner, 'summarize', return_value=groups), \
                 patch.object(self.runner, 'render') as render, \
                 patch.object(self.runner, 'sha', side_effect=fake_sha), \
                 patch.object(sys, 'argv', [str(RUNNER), '--output', str(output)]), \
                 contextlib.redirect_stdout(io.StringIO()):
                try:
                    returned = self.runner.main()
                except Exception as error:
                    failure = error
            report = json.loads((output / 'report.json').read_text())
            answers = {answer['gap_ns']: answer['verdict'] for answer in report['answers']}
            self.assertEqual(answers[300], 'demonstrated_feasible')
            self.assertEqual(answers[150], 'unknown')
            render.assert_not_called()
            self.assertFalse((output / 'index.html').exists())
            if source_changes:
                self.assertNotEqual(report['source_hashes'], report['source_hashes_after_run'])
            return returned, failure, report

    def test_control_flow_only_formal_unknown_retains_evidence_without_html(self):
        returned, failure, report = self.exercise('unknown')
        self.assertEqual(returned, 2)
        self.assertIsNone(failure)
        self.assertEqual(report['status'], 'inconclusive')

    def test_control_flow_only_formal_error_retains_evidence_without_html(self):
        _, failure, report = self.exercise('error')
        self.assertIsInstance(failure, ValueError)
        self.assertIn('formal bound and nonvacuity control', str(failure))
        self.assertEqual(report['status'], 'error')

    def test_control_flow_only_changed_source_overrides_formal_unknown(self):
        _, failure, report = self.exercise('unknown', source_changes=True)
        self.assertIsInstance(failure, ValueError)
        self.assertEqual(str(failure), 'A source input changed during the demonstration')
        self.assertEqual(report['status'], 'error')


if __name__ == '__main__':
    unittest.main()
