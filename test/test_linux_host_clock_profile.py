# SPDX-License-Identifier: GPL-2.0-only
"""Physical host transcript controls; these do not exercise a Linux kernel."""
import unittest
from experiments.linux_host_bridge import host
from experiments.linux_host_bridge.test_host import Board, Bridge, Clock, Observer

clocks = host.clock_profiles


class CapturingBoard(Board):
    def __init__(self, clock):
        super().__init__(clock)
        self.arguments = []

    def call(self, op, **kwargs):
        self.arguments.append((op, kwargs))
        return super().call(op, **kwargs)


class HostClockProfileTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.board = CapturingBoard(self.clock)
        self.bridge, self.observer = Bridge(self.clock), Observer(self.clock)
        self.routes = dict(hardware_profile='flex-v3', pin_mapping=[0, 1, 2, 3], writable_mask=4)
        for receipt in (self.board.arm, self.board.final):
            receipt.update(self.routes)
            receipt.update(clocks.identity(clocks.EXPERIMENTAL))
        self.board.arm['status'] = self.board.final['event_status'] = 0x20

    def run_case(self):
        return host.run(self.board, self.bridge, self.observer, self.clock,
                        clock_profile=clocks.EXPERIMENTAL, **self.routes)

    def test_explicit_contract_transmitted_and_checked_at_each_boundary(self):
        result = self.run_case()
        self.assertTrue(result['fixture_valid'], result)
        self.assertIn(('arm', clocks.identity(clocks.EXPERIMENTAL)), self.board.arguments)
        self.assertEqual(result['lease_ns'], 20_000_000)
        self.assertEqual(result['active_limit_us'], 24_000)
        self.assertEqual(result['board_final']['post_event_status'], 0x80)
        self.assertIn('subsequent IRQ/I2C latency is not bounded', result['lease_scope'])

    def test_bad_description_prevents_arm_or_trigger(self):
        for key, value in [('clock_profile', clocks.DEFAULT), ('frequency_hz', 20_000_000),
                           ('active_limit_us', 50_000), ('active_limit_us', 24_000.0)]:
            self.setUp()
            self.board.arm[key] = value
            result = self.run_case()
            self.assertFalse(result['fixture_valid'], result)
            self.assertEqual(self.board.calls, ['describe'])
            self.assertEqual(self.bridge.calls, [])

    def test_missing_40mhz_fields_are_not_treated_as_legacy_receipts(self):
        for key in ('clock_profile', 'active_limit_us'):
            self.setUp()
            del self.board.arm[key]
            self.assertFalse(self.run_case()['fixture_valid'])
            self.assertEqual(self.board.calls, ['describe'])

    def test_contract_change_after_description_prevents_trigger(self):
        original = self.board.call
        def change(op, **kwargs):
            if op == 'arm':
                self.board.arm['active_limit_us'] = 50_000
            return original(op, **kwargs)
        self.board.call = change
        self.assertFalse(self.run_case()['fixture_valid'])
        self.assertEqual(self.bridge.calls, [])

    def test_final_profile_or_deadline_change_invalidates_trial(self):
        for key, value in [('frequency_hz', 20_000_000), ('active_limit_us', 50_000),
                           ('clock_profile', clocks.DEFAULT)]:
            self.setUp()
            self.board.final[key] = value
            self.assertFalse(self.run_case()['fixture_valid'])

    def test_lease_does_not_make_late_or_absent_p2_valid(self):
        for elapsed in (24_000, 26_208, 40_000):
            self.setUp()
            self.board.final['event_elapsed_us'] = elapsed
            result = self.run_case()
            self.assertFalse(result['fixture_valid'])
            self.assertEqual(len(self.bridge.calls), 1)
            self.assertIn('outside accepted arming window', result['fixture_error'])
        self.setUp()
        self.board.final['event_seen'] = False
        self.assertFalse(self.run_case()['fixture_valid'])

    def test_last_valid_microsecond_can_be_latched_before_later_watchdog(self):
        self.board.final['event_elapsed_us'] = 23_999
        result = self.run_case()
        self.assertTrue(result['fixture_valid'], result)
        self.assertEqual(result['board_final']['post_event_status'], 0x80)

    def test_20ms_usb_and_kernel_lease_rejections_remain(self):
        self.board.delay = 20_000_000
        self.assertFalse(self.run_case()['fixture_valid'])
        self.assertEqual(self.bridge.calls, [])
        self.setUp()
        self.bridge.pause_before_kernel = 20_000_000
        self.assertFalse(self.run_case()['fixture_valid'])

    def test_invalid_profile_or_non_candidate_hardware_does_no_io(self):
        for timing, hardware in [('unknown', 'flex-v3'), (clocks.EXPERIMENTAL, 'flex-v2')]:
            with self.assertRaises(ValueError):
                host.run(self.board, self.bridge, self.observer, self.clock,
                         hardware_profile=hardware, clock_profile=timing)
        self.assertEqual(self.board.calls, [])
        self.assertEqual(self.bridge.calls, [])


if __name__ == '__main__':
    unittest.main()
