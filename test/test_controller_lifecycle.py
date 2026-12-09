# SPDX-License-Identifier: Apache-2.0
"""The standalone callback sweep must reject incomplete and stale uploads."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.controller_lifecycle import probe


class ControllerLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = probe.run_sweep()

    def test_complete_failure_and_retry_inventory(self):
        report = self.report
        self.assertTrue(report['passed'])
        self.assertEqual(report['normal_upload_callbacks'], 243)
        self.assertEqual(report['normal_upload_commands'], 9)
        failures = report['callback_failure_cases']
        self.assertEqual(len(failures), 729)
        self.assertEqual(len(report['completed_rejection_retry_cases']), 9)
        for kind in ('OSError', 'MemoryError', 'KeyboardInterrupt'):
            self.assertEqual({c['callback'] for c in failures if c['failure'] == kind},
                             set(range(1, 244)))

    def test_every_failed_upload_discards_receipts_and_refuses_arm(self):
        for case in self.report['callback_failure_cases'] + self.report['completed_rejection_retry_cases']:
            with self.subTest(case=case):
                for key in ('passed', 'stale_receipt_cleared', 'stale_arm_rejected_without_io', 'peer_unchanged'):
                    self.assertIs(case[key], True)
        self.assertTrue(all(c['session_invalidated'] for c in self.report['callback_failure_cases']))

    def test_receipt_binds_probe_and_controller_sources(self):
        self.assertEqual(self.report['sources'], probe.source_hashes())
        self.assertIn('experiments/controller_lifecycle/probe.py', self.report['sources'])

    def test_existing_receipt_is_refused_before_running(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'result.json'
            path.write_text('retained observation\n')
            with patch.object(probe, 'run_sweep') as sweep:
                with self.assertRaises(FileExistsError):
                    probe.main(['--output', str(path)])
                sweep.assert_not_called()
            self.assertEqual(path.read_text(), 'retained observation\n')

    def test_probe_rejects_an_arm_that_returns_success(self):
        device = probe.Transport()
        c = probe.controller(device)
        c.arm = lambda: {'state': 'armed'}
        with self.assertRaisesRegex(probe.ProbeError, 'stale image permitted ARM'):
            probe.reject_stale_arm(c, device)


if __name__ == '__main__':
    unittest.main()
