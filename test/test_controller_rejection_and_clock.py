# SPDX-License-Identifier: Apache-2.0
"""Completed rejection handshakes are recoverable; PWM cannot be stepped."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'demo/asic-bringup'), str(ROOT / 'demo/asic-startup')]
from continuous import ContinuousLoader
from flex_host import CommandRejected, Link
from loader import Loader, LoaderError


class ControllerRejectionAndClockTests(unittest.TestCase):
    def controller(self, cls=Loader):
        controller = object.__new__(cls)
        controller.hardware_profile = 'flex-v3'
        controller.engine_index = 0
        controller.commands = 0
        controller.prepared = True
        controller.armed_at = None
        controller.finished = False
        controller.phase = 'continuous' if cls is ContinuousLoader else 'manual'
        controller.image = {'program_sha256': 'unchanged'}
        controller._ownership = lambda: None
        self.io = []
        controller.tt = SimpleNamespace(
            clk=lambda level: self.io.append(('clock', level)),
            reset_project=lambda value: self.io.append(('reset', value)),
            uio_oe_pico=SimpleNamespace(value=0), is_auto_clocking=True)
        controller.sleep_ms = lambda delay: self.io.append(('sleep', delay))
        # Exercise the real shared-link framing and ACK checks. This small
        # device stub rejects command commits until selected-engine STOP.
        state = {'raw': 0, 'request': 0, 'low': 0, 'high': 0, 'reject': True}
        def write(value):
            self.io.append(('write', value))
            if value & 1 == state['request']:
                return
            state['request'] = value & 1
            transport, nibble = (value >> 1) & 3, value >> 4
            if transport == 0:
                state['low'] = nibble
            elif transport == 1:
                state['high'] = nibble
            elif transport == 2 and nibble == 3 and not (state['low'] | state['high'] << 4):
                state['reject'] = False
            state['raw'] = state['request'] | (128 if transport == 2 and state['reject'] else 0)
            controller.tt.uo_out.value = state['raw']
        controller.tt.uo_out = SimpleNamespace(value=0)
        controller._link = Link(write, lambda: state['raw'], lambda count: None)
        return controller

    def test_acknowledged_rejection_allows_selected_stop_and_retry(self):
        for cls in (Loader, ContinuousLoader):
            with self.subTest(controller=cls.__name__):
                controller = self.controller(cls)
                with self.assertRaisesRegex(LoaderError, 'rejected command'):
                    controller._command(3, 1)
                self.assertTrue(controller.prepared)
                self.assertTrue(controller._link.valid)
                self.assertEqual(controller.image, {'program_sha256': 'unchanged'})
                controller.stop()
                controller._command(3, 1)
                self.assertEqual(controller.commands, 2)
                self.assertTrue(all(kind == 'write' for kind, _ in self.io))
                self.assertTrue(all(not value & 8 for _, value in self.io), 'must not address the peer')

    def test_incomplete_handshake_still_invalidates_controller(self):
        controller = self.controller()
        controller._link.advance = lambda clocks: None
        controller._link.read_uo = lambda: 0  # ACK cannot follow the first toggle.
        with self.assertRaisesRegex(LoaderError, 'ACK timeout'):
            controller._command(3, 1)
        self.assertFalse(controller.prepared)
        self.assertFalse(controller._link.valid)
        self.assertIsNone(controller.image)
        self.assertTrue(all(kind == 'write' for kind, _ in self.io))

    def test_peer_rejection_does_not_invalidate_the_shared_link(self):
        controller = self.controller(ContinuousLoader)
        def reject(words):
            raise CommandRejected('peer rejected with completed ACK')
        controller._link.engine = lambda index: SimpleNamespace(replace=reject)
        with self.assertRaisesRegex(LoaderError, 'peer rejected'):
            controller.start_peer(1, [0], pin_mapping=(4, 5, 6, 7), writable_mask=15)
        self.assertTrue(controller.prepared)
        self.assertTrue(controller._link.valid)
        self.assertEqual(self.io, [])

    def test_continuous_step_refuses_before_clock_or_other_io(self):
        controller = self.controller(ContinuousLoader)
        for clocks in (0, 1, 100000, True, -1):
            with self.subTest(clocks=clocks):
                with self.assertRaisesRegex(LoaderError, 'continuous PWM clock'):
                    controller.step(clocks)
                self.assertEqual(self.io, [])
                self.assertTrue(controller.tt.is_auto_clocking)
                self.assertTrue(controller.prepared)
                self.assertTrue(controller._link.valid)


if __name__ == '__main__':
    unittest.main()
