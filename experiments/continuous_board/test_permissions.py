# SPDX-License-Identifier: Apache-2.0
"""ARM must never attribute another engine's output to an input-only P2."""
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'demo/asic-bringup'), str(ROOT/'demo/asic-startup')]
from continuous import ContinuousLoader
from loader import LoaderError
from routing_host import validate_routes


class PermissionTests(unittest.TestCase):
    def controller(self, mask):
        controller = object.__new__(ContinuousLoader)
        controller.hardware_profile = 'flex-v3'
        controller.engine_index = 0
        controller.pin_mapping, controller.writable_mask = validate_routes((0, 1, 6, 3), mask)
        controller.armed_at = controller.event = controller.monitor_error = None
        controller.finished = False
        controller.image = dict(program_word_count=64, program_sha256='test-image')
        controller.status_mask, controller.running_mask = 0xe0, 0x20
        controller.board_identity = 'mocked transport'
        controller.tt = SimpleNamespace(uo_out=SimpleNamespace(value=0), uio_out=SimpleNamespace(value=0))
        controller.ticks_us = lambda: 100
        controller.ticks_diff = lambda current, previous: current-previous
        controller._ownership = lambda: None
        calls = []
        def receipt():
            calls.append('readback')
            return dict(pin_mapping=list(controller.pin_mapping), writable_mask=mask)
        def command(op, value):
            calls.append((op, value))
            controller.tt.uo_out.value = 0x20
        controller._routing_receipt, controller._command = receipt, command
        return controller, calls

    def test_input_only_p2_cannot_arm_or_claim_peer_rise(self):
        for mask in (0, 3):
            with self.subTest(mask=mask):
                controller, calls = self.controller(mask)
                with self.assertRaisesRegex(LoaderError, 'P2 write permission'):
                    controller.arm()
                self.assertEqual(calls, [])
                self.assertIsNone(controller.armed_at)
                controller.tt.uio_out.value = 1 << 6  # peer drives our input alias
                with self.assertRaisesRegex(LoaderError, 'no active trial'):
                    controller.poll()
                self.assertIsNone(controller.event)

    def test_writable_p2_arms_and_observes_cross_bank_event(self):
        controller, calls = self.controller(4)
        self.assertEqual(controller.arm()['state'], 'armed')
        self.assertEqual(calls, ['readback', (3, 1)])
        controller.tt.uio_out.value = 1 << 6
        self.assertTrue(controller.poll()['event_seen'])

    def test_generic_input_only_descriptor_stays_valid(self):
        self.assertEqual(validate_routes((0, 1, 6, 3), 0), ((0, 1, 6, 3), 0))


if __name__ == '__main__':
    unittest.main()
