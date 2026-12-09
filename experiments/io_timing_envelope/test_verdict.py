#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise honest adverse outcomes, CLI semantics and qualified-source guards."""
import argparse
import copy
import hashlib
import json
import re
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import audit
import binding
import restore


class VerdictChecks(unittest.TestCase):
    def altered_metric_audit(self, case, corner, key, value):
        """Change a raw observation and its digest/summary together, preserving integrity."""
        record = json.loads((RUN / 'result.json').read_text())
        log_path = RUN / case / corner / 'sta.log'
        text = log_path.read_text()
        metric = key + '__corner:' + corner
        job = next(job for job in record['jobs'] if (job['case'], job['corner']) == (case, corner))
        old = job['metrics'][metric]
        lines = text.splitlines(keepends=True)
        matches = [i for i, line in enumerate(lines) if line.startswith('%OL_METRIC_') and line.split()[1] == metric]
        self.assertEqual(len(matches), 1)
        index = matches[0]
        kind = lines[index].split()[0]
        lines[index] = f'{kind} {metric} {value}\n'
        data = ''.join(lines).encode()
        job['metrics'][metric] = value
        job['log_sha256'] = hashlib.sha256(data).hexdigest()
        replacements = {log_path: data, RUN / 'result.json': json.dumps(record).encode()}
        for filename, body in re.findall(r'%OL_CREATE_REPORT (\S+)\n(.*?)%OL_END_REPORT', data.decode(), re.S):
            replacements[log_path.parent / filename] = body.encode()
        read_bytes, read_text = Path.read_bytes, Path.read_text
        def bytes_for(path):
            return replacements[path] if path in replacements else read_bytes(path)
        def text_for(path, *args, **kwargs):
            return replacements[path].decode() if path in replacements else read_text(path, *args, **kwargs)
        with patch.object(Path, 'read_bytes', bytes_for), patch.object(Path, 'read_text', text_for):
            result = audit.audit(RUN, REF)
        self.assertNotEqual(old, value)
        self.assertEqual(result['integrity_status'], 'verified')
        return result

    def assert_rejected_and_retained(self, result):
        self.assertEqual(result['engineering_verdict']['status'], 'rejected')
        self.assertEqual(audit.exit_code(result), 2)
        self.assertEqual(audit.exit_code(result, integrity_only=True), 0)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'audit.json'
            argv = ['audit.py', str(RUN), '--reference', str(REF), '--output', str(output)]
            with patch.object(sys, 'argv', argv), patch.object(audit, 'audit', return_value=result), patch('builtins.print'):
                self.assertEqual(audit.main(), 2)
            self.assertEqual(json.loads(output.read_text()), result)
            with patch.object(sys, 'argv', argv + ['--integrity-only']), patch.object(audit, 'audit', return_value=result), patch('builtins.print'):
                self.assertEqual(audit.main(), 0)
            with patch.object(sys, 'argv', ['restore.py', '--output', directory]), patch.object(restore, 'restore', return_value=result), patch('builtins.print'):
                self.assertEqual(restore.main(), 2)

    def test_success_has_two_explicit_verdicts(self):
        self.assertEqual(GOOD['integrity_status'], 'verified')
        self.assertEqual(GOOD['engineering_verdict']['status'], 'accepted')
        self.assertEqual(GOOD['sta_jobs'], len(PLAN['cases']) * len(PLAN['corners']))
        self.assertEqual(audit.exit_code(GOOD), 0)

    def test_intact_negative_slack_is_rejected(self):
        result = self.altered_metric_audit('load', PLAN['corners'][0], 'timing__setup__ws', -0.25)
        self.assertFalse(result['main_cases_pass'])
        self.assert_rejected_and_retained(result)

    def test_intact_missed_cap_control_is_rejected(self):
        result = self.altered_metric_audit('cap-control', PLAN['corners'][0], 'design__max_cap_violation__count', 0)
        self.assertFalse(result['cap_control_rejected_all_corners'])
        self.assert_rejected_and_retained(result)

    def test_prediction_discrepancy_alone_is_rejected(self):
        result = copy.deepcopy(GOOD)
        result['prediction_discrepancies'] = [{'case': 'control', 'reason': 'test-only discrepancy'}]
        result['engineering_verdict'] = audit.engineering_verdict(result)
        self.assert_rejected_and_retained(result)

    def test_false_summary_cannot_be_promoted(self):
        for key in ('main_cases_pass', 'cap_control_rejected_all_corners'):
            with self.subTest(key=key):
                result = copy.deepcopy(GOOD)
                result[key] = False
                self.assertEqual(audit.engineering_verdict(result)['status'], 'rejected')

    def test_integrity_failure_is_not_an_engineering_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'audit.json'
            argv = ['audit.py', str(RUN), '--reference', str(REF), '--output', str(output), '--integrity-only']
            with patch.object(sys, 'argv', argv), patch.object(audit, 'audit', side_effect=ValueError('altered input')), patch('builtins.print'):
                self.assertEqual(audit.main(), 1)
            saved = json.loads(output.read_text())
            self.assertEqual(saved['integrity_status'], 'failed')
            self.assertEqual(saved['engineering_verdict']['status'], 'not_evaluated')

    def test_existing_output_is_not_modified_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            sentinel = Path(directory) / 'keep.txt'
            sentinel.write_text('keep')
            with patch.object(sys, 'argv', ['restore.py', '--output', directory]), patch('builtins.print'):
                self.assertEqual(restore.main(), 1)
            self.assertEqual(list(Path(directory).iterdir()), [sentinel])
            self.assertEqual(sentinel.read_text(), 'keep')

    def test_package_rejects_same_archive_and_summary_before_restoring(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            existing = root / 'keep.txt'
            existing.write_text('original evidence')
            destination = root / 'packet'
            result = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'experiments/io_timing_envelope/package.py'),
                 '--restoration', str(root / 'restored'), '--output', str(destination),
                 '--summary', str(root / '.' / 'packet'), '--tests', str(existing)],
                capture_output=True, text=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Archive and summary paths must be different', result.stderr)
            self.assertEqual(list(root.iterdir()), [existing])
            self.assertEqual(existing.read_text(), 'original evidence')

    def test_current_qualified_source_binding(self):
        result = binding.verify_binding(ROOT, PLAN, REF)
        self.assertEqual(result['clock_period_ns'], PLAN['clock_period_ns'])
        self.assertEqual(result['supported_release_clock_hz'] * result['clock_period_ns'], 1e9)
        self.assertIn('did not capture production RTL/config', result['scope'])

    def test_changed_rtl_rejected(self):
        read = Path.read_bytes
        target = ROOT / 'src/flex_core.v'
        with patch.object(Path, 'read_bytes', lambda p: read(p) + b'\n// changed\n' if p == target else read(p)):
            with self.assertRaisesRegex(ValueError, 'differs from qualified RTL'):
                binding.verify_binding(ROOT, PLAN, REF)

    def test_changed_configuration_rejected(self):
        read = Path.read_text
        target = ROOT / 'src/config.json'
        def modified(path, *args, **kwargs):
            text = read(path, *args, **kwargs)
            if path == target:
                data = json.loads(text)
                data['CLOCK_PERIOD'] = 60
                return json.dumps(data)
            return text
        with patch.object(Path, 'read_text', modified):
            with self.assertRaisesRegex(ValueError, 'Physical settings differ'):
                binding.verify_binding(ROOT, PLAN, REF)

    def test_plan_clock_must_match_qualified_clock(self):
        plan = copy.deepcopy(PLAN)
        plan['clock_period_ns'] = 60
        with self.assertRaisesRegex(ValueError, 'Study clock differs'):
            binding.verify_binding(ROOT, plan, REF)

    def test_plan_baseline_requires_matching_git_bytes(self):
        plan = copy.deepcopy(PLAN)
        plan['baseline_commit'] = '0' * 40
        with self.assertRaisesRegex(ValueError, 'Required local Git source object is missing'):
            binding.verify_binding(ROOT, plan, REF)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    ROOT = Path(__file__).resolve().parents[2]
    RUN, REF = args.run.resolve(), args.reference.resolve()
    PLAN = json.loads((RUN / 'source/experiments/io_timing_envelope/plan.json').read_text())
    GOOD = audit.audit(RUN, REF)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(VerdictChecks))
    if args.output:
        args.output.write_text(json.dumps({'schema': 'io-timing-verdict-tests-v1', 'tests': result.testsRun,
            'failures': len(result.failures), 'errors': len(result.errors), 'skips': len(result.skipped),
            'status': 'passed' if result.wasSuccessful() else 'failed', 'solver_executed': False,
            'test_source_sha256': binding.sha(Path(__file__)),
            'auditor_sha256': binding.sha(Path(audit.__file__)),
            'reference_plan_sha256': binding.sha(RUN / 'source/experiments/io_timing_envelope/plan.json')}, indent=2) + '\n')
    sys.exit(0 if result.wasSuccessful() else 1)
