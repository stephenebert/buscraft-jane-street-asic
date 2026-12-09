# SPDX-License-Identifier: Apache-2.0
"""A failed transport or shutdown cannot leave a reusable controller receipt."""
from pathlib import Path
import json
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'demo/asic-bringup'), str(ROOT / 'demo/asic-startup')]
from continuous import ContinuousLoader, run_server
from loader import Loader, LoaderError
from startup import prepare, SDK_REVISION, StartupError


class ControllerCleanupTests(unittest.TestCase):
    def controller(self, failing):
        attempts = []
        controller = object.__new__(ContinuousLoader)
        controller.prepared = True
        controller.finished = False
        controller.image = {'program_sha256': 'old'}
        controller.event = {'event_seen': True}
        controller.armed_at = 123
        controller.hardware_profile = 'flex-v3'
        controller._link = SimpleNamespace(valid=True)
        def operation(name):
            self.assertFalse(controller.prepared)
            self.assertFalse(controller._link.valid)
            self.assertTrue(controller.finished)
            self.assertIsNone(controller.image)
            self.assertIsNone(controller.event)
            attempts.append(name)
            if name in failing:
                raise OSError('deliberate ' + name + ' failure')
            if name == 'stop':
                controller.tt.is_auto_clocking = False
            if name == 'low':
                controller.tt.clock_level = 0
        class Enable:
            @property
            def value(self): return 255
            @value.setter
            def value(self, value):
                self.assertEqual(value, 0)
                operation('release')
        enable = Enable()
        enable.assertEqual = self.assertEqual
        controller.tt = SimpleNamespace(
            reset_project=lambda value: operation('reset'),
            clock_project_stop=lambda: operation('stop'),
            pins=SimpleNamespace(project_clk_driven_by_RP2=lambda value: operation('ownership')),
            clk=lambda value: operation('low'), uio_oe_pico=enable,
            is_auto_clocking=True, clock_level=1)
        return controller, attempts

    def test_clock_cleanup_continues_after_failure_with_successful_reset(self):
        expected = ['reset', 'stop', 'ownership', 'low', 'release']
        for step in expected[1:]:
            with self.subTest(step=step):
                controller, attempts = self.controller([step])
                with self.assertRaisesRegex(LoaderError, 'shutdown incomplete') as failure:
                    controller.close()
                self.assertIn('deliberate ' + step + ' failure', str(failure.exception))
                self.assertEqual(attempts, expected)

    def test_failed_reset_preserves_existing_clock_and_attempts_pico_release(self):
        for running, level in ((True, 1), (False, 0), (False, 1)):
            with self.subTest(running=running, level=level):
                controller, attempts = self.controller(['reset'])
                controller.tt.is_auto_clocking = running
                controller.tt.clock_level = level
                with self.assertRaisesRegex(LoaderError, 'clock left unchanged'):
                    controller.close()
                self.assertEqual(attempts, ['reset', 'release'])
                self.assertEqual(controller.tt.is_auto_clocking, running)
                self.assertEqual(controller.tt.clock_level, level)

    def test_multiple_shutdown_errors_are_reported_not_success(self):
        controller, attempts = self.controller(['reset', 'release'])
        with self.assertRaises(LoaderError) as failure:
            controller.close()
        self.assertIn('reset failure', str(failure.exception))
        self.assertIn('release failure', str(failure.exception))
        self.assertEqual(attempts, ['reset', 'release'])
        self.assertTrue(controller.tt.is_auto_clocking)

    def test_successful_close_is_terminal(self):
        controller, attempts = self.controller([])
        self.assertEqual(controller.close()['state'], 'closed')
        self.assertEqual(len(attempts), 5)
        self.assertIsNone(controller.armed_at)

    def test_input_and_output_errors_attempt_shutdown(self):
        for direction in ('input', 'output'):
            for cleanup_fails in (False, True):
                with self.subTest(direction=direction, cleanup_fails=cleanup_fails):
                    original = OSError('deliberate transport failure')
                    closes = []
                    def close():
                        closes.append(True)
                        if cleanup_fails:
                            raise LoaderError('deliberate shutdown failure')
                    def read():
                        if direction == 'input': raise original
                        return '{"id":1,"op":"describe"}\n'
                    def write(value):
                        if direction == 'output': raise original
                        raise AssertionError('unexpected write')
                    loader = SimpleNamespace(close=close, describe=lambda: {}, hardware_profile='flex-v3')
                    with self.assertRaises((OSError, LoaderError)) as failure:
                        run_server(loader, SimpleNamespace(readline=read), SimpleNamespace(write=write))
                    self.assertEqual(closes, [True])
                    if cleanup_fails:
                        self.assertIs(failure.exception.__cause__, original)
                        self.assertIn('transport failure', str(failure.exception))
                        self.assertIn('shutdown failure', str(failure.exception))
                    else:
                        self.assertIs(failure.exception, original)

    def test_server_does_not_deny_reset_after_failed_close(self):
        controller, attempts = self.controller(['stop'])
        responses = []
        run_server(controller, SimpleNamespace(readline=lambda: '{"id":1,"op":"close"}\n'),
                   SimpleNamespace(write=lambda line: responses.append(json.loads(line))))
        self.assertEqual(len(responses), 1)
        self.assertFalse(responses[0]['ok'])
        self.assertTrue(responses[0]['global_shutdown_attempted'])
        self.assertIsNone(responses[0]['global_reset_issued'])
        self.assertIn('deliberate stop failure', responses[0]['error'])
        self.assertEqual(attempts, ['reset', 'stop', 'ownership', 'low', 'release'])

    def reset_failure_board(self):
        calls = []
        class Enable:
            @property
            def value(self): return 0
            @value.setter
            def value(self, value): calls.append('release')
        def reset(value):
            calls.append('reset')
            raise OSError('deliberate reset failure before assertion')
        board = SimpleNamespace(mode=1, manual_project_clock=None, apply_configs=True,
                                is_auto_clocking=True, reset_project=reset,
                                clock_project_stop=lambda: calls.append('stop'),
                                pins=SimpleNamespace(project_clk_driven_by_RP2=lambda value: calls.append('ownership')),
                                clk=lambda value: calls.append('low'), uio_oe_pico=Enable())
        return board, calls

    def test_startup_reset_failure_keeps_clock_running_and_releases_pico(self):
        board, calls = self.reset_failure_board()
        with self.assertRaisesRegex(StartupError, 'clock left unchanged'):
            prepare(board, object(), lambda ms: None, sdk_revision=SDK_REVISION,
                    exclusive_controls=True, compatible_board=True,
                    hardware_profile='legacy-v1', design_profile='legacy-v1')
        self.assertEqual(calls, ['reset', 'reset', 'release'])
        self.assertTrue(board.is_auto_clocking)

    def test_legacy_recovery_reset_failure_keeps_clock_running_and_invalidates(self):
        board, calls = self.reset_failure_board()
        controller = object.__new__(Loader)
        controller.tt = board
        controller.hardware_profile = 'legacy-v1'
        controller.prepared = True
        controller.image = {'old': True}
        controller.event = {'old': True}
        controller._link = SimpleNamespace(valid=True)
        with self.assertRaisesRegex(LoaderError, 'clock left unchanged') as failure:
            controller._recover(RuntimeError('original load failure'))
        self.assertIn('original load failure', str(failure.exception))
        self.assertFalse(controller.prepared)
        self.assertFalse(controller._link.valid)
        self.assertIsNone(controller.image)
        self.assertIsNone(controller.event)
        self.assertEqual(calls, ['reset', 'release'])
        self.assertTrue(board.is_auto_clocking)


if __name__ == '__main__':
    unittest.main()
