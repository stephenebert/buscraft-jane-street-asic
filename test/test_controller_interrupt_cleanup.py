# SPDX-License-Identifier: Apache-2.0
"""Operator interrupts must clean up without pretending the command succeeded."""
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'demo/asic-bringup'), str(ROOT / 'demo/asic-startup')]
from continuous import ContinuousLoader, run_server
from loader import Loader
from startup import _shutdown, prepare, SDK_REVISION


class ControllerInterruptTests(unittest.TestCase):
    def board(self, failures=None):
        attempts = []
        failures = failures or {}
        def action(name):
            attempts.append(name)
            if name in failures:
                raise failures[name]
        class Enable:
            @property
            def value(self): return 0
            @value.setter
            def value(self, value): action('release')
        board = SimpleNamespace(mode=1, manual_project_clock=None, apply_configs=True,
            reset_project=lambda value: action('reset'),
            clock_project_stop=lambda: action('stop'),
            pins=SimpleNamespace(project_clk_driven_by_RP2=lambda value: action('ownership')),
            clk=lambda value: action('low'), uio_oe_pico=Enable())
        return board, attempts

    def controller(self, failures=None):
        controller = object.__new__(ContinuousLoader)
        controller.tt, attempts = self.board(failures)
        controller.prepared, controller.finished = True, False
        controller.image, controller.event, controller.armed_at = {'old': 1}, {'old': 1}, 123
        controller.monitor_error = None
        controller.hardware_profile = 'flex-v3'
        controller.engine_index, controller.commands = 0, 0
        controller._link = SimpleNamespace(valid=True)
        return controller, attempts

    def assert_invalid(self, controller):
        self.assertFalse(controller.prepared)
        self.assertFalse(controller._link.valid)
        self.assertIsNone(controller.image)
        self.assertIsNone(controller.event)

    def test_shutdown_interrupts_still_attempt_remaining_cleanup(self):
        order = ['reset', 'stop', 'ownership', 'low', 'release']
        for kind in (KeyboardInterrupt, SystemExit):
            for step in order:
                with self.subTest(kind=kind.__name__, step=step):
                    original = kind('operator stop')
                    board, attempts = self.board({step: original})
                    with self.assertRaises(kind) as caught:
                        _shutdown(board)
                    self.assertIs(caught.exception, original)
                    self.assertEqual(attempts, ['reset', 'release'] if step == 'reset' else order)

    def test_startup_interrupt_preserved_after_reset_cleanup_interrupt(self):
        for kind in (KeyboardInterrupt, SystemExit):
            with self.subTest(kind=kind.__name__):
                original = kind('startup interruption')
                board, attempts = self.board({'reset': original})
                with self.assertRaises(kind) as caught:
                    prepare(board, object(), lambda ms: None, sdk_revision=SDK_REVISION,
                            exclusive_controls=True, compatible_board=True,
                            hardware_profile='legacy-v1', design_profile='legacy-v1')
                self.assertIs(caught.exception, original)
                self.assertEqual(attempts, ['reset', 'reset', 'release'])

    def test_close_interrupt_invalidates_receipts_and_attempts_release(self):
        controller, attempts = self.controller({'reset': KeyboardInterrupt('stop')})
        with self.assertRaises(KeyboardInterrupt):
            controller.close()
        self.assert_invalid(controller)
        self.assertTrue(controller.finished)
        self.assertIsNone(controller.armed_at)
        self.assertEqual(attempts, ['reset', 'release'])

    def test_command_interrupt_invalidates_without_resetting_peer(self):
        for kind in (KeyboardInterrupt, SystemExit):
            for cleanup_interrupts in (False, True):
                with self.subTest(kind=kind.__name__, cleanup_interrupts=cleanup_interrupts):
                    original = kind('command interrupted')
                    controller, attempts = self.controller(
                        {'release': SystemExit('cleanup interrupted')} if cleanup_interrupts else None)
                    def interrupt(*args): raise original
                    controller._ownership = lambda: None
                    controller._link._command = interrupt
                    with self.assertRaises(kind) as caught:
                        Loader._command(controller, 3, 1)
                    self.assertIs(caught.exception, original)
                    self.assert_invalid(controller)
                    self.assertEqual(controller.commands, 0)
                    self.assertEqual(attempts, ['release'])

    def test_monitor_interrupt_is_propagated_and_peer_is_not_reset(self):
        for kind in (KeyboardInterrupt, SystemExit):
            with self.subTest(kind=kind.__name__):
                original = kind('monitor interrupted')
                controller, attempts = self.controller()
                def interrupt(): raise original
                controller.poll = interrupt
                with self.assertRaises(kind) as caught:
                    controller.monitor()
                self.assertIs(caught.exception, original)
                self.assert_invalid(controller)
                self.assertEqual(attempts, ['release'])

    def test_serial_transport_interrupt_closes_and_propagates(self):
        # Ending the serial transport owns global close, as EOF/OSError do.
        for kind in (KeyboardInterrupt, SystemExit):
            for direction in ('read', 'write', 'flush'):
                for cleanup_interrupts in (False, True):
                    with self.subTest(kind=kind.__name__, direction=direction,
                                      cleanup_interrupts=cleanup_interrupts):
                        original = kind('transport interrupted')
                        controller, attempts = self.controller(
                            {'reset': SystemExit('cleanup interrupted')} if cleanup_interrupts else None)
                        controller.describe = lambda: {}
                        def read():
                            if direction == 'read': raise original
                            return '{"id":1,"op":"describe"}\n'
                        def write(value):
                            if direction == 'write': raise original
                        def flush():
                            if direction == 'flush': raise original
                        with self.assertRaises(kind) as caught:
                            run_server(controller, SimpleNamespace(readline=read),
                                       SimpleNamespace(write=write, flush=flush))
                        self.assertIs(caught.exception, original)
                        self.assert_invalid(controller)
                        self.assertTrue(controller.finished)
                        self.assertEqual(attempts, ['reset', 'release'] if cleanup_interrupts else
                                         ['reset', 'stop', 'ownership', 'low', 'release'])

    def test_serial_command_interrupt_does_not_reset_peer_or_send_error_reply(self):
        for operation in ('describe', 'arm', 'poll', 'monitor'):
            for kind in (KeyboardInterrupt, SystemExit):
                with self.subTest(operation=operation, kind=kind.__name__):
                    original = kind('operation interrupted')
                    controller, attempts = self.controller()
                    def interrupt(*args): raise original
                    setattr(controller, operation, interrupt)
                    if operation == 'monitor':
                        controller.arm = lambda: {'state': 'armed'}
                    responses = []
                    request = '{"id":1,"op":"%s"}\n' % ('arm' if operation == 'monitor' else operation)
                    with self.assertRaises(kind) as caught:
                        run_server(controller, SimpleNamespace(readline=lambda: request),
                                   SimpleNamespace(write=responses.append))
                    self.assertIs(caught.exception, original)
                    self.assert_invalid(controller)
                    self.assertEqual(attempts, ['release'])
                    self.assertEqual(len(responses), 1 if operation == 'monitor' else 0)
                    self.assertFalse(controller.finished)


if __name__ == '__main__':
    unittest.main()
