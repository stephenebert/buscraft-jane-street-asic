# SPDX-License-Identifier: Apache-2.0
"""Actual host/server framing over a local PTY; board and kernel are stubs.

This checks acceptance and cleanup, not USB timing or electrical behavior.
The host trial clock is deterministic; BoardSerial retains its real timeout.
"""
import json
import os
import pty
import select
import threading
import unittest

from experiments.controller_lifecycle.probe import Transport, controller
from experiments.linux_host_bridge import host
from experiments.linux_host_bridge.test_host import Clock, Bridge, Observer
from continuous import run_server
from loader import LoaderError
from mcp_trigger_image import WORDS


class SerialTrial:
    def __init__(self, fault):
        self.fault = fault
        self.requests, self.replies, self.errors = [], [], []
        self.monitor_end = None
        self.device = Transport()
        self.controller = controller(self.device)
        self.controller.replace(WORDS)
        self.clock, self.triggered = Clock(), threading.Event()
        self.bridge, self.observer = Bridge(self.clock), Observer(self.clock)
        trigger = self.bridge.trigger

        def fire(generation, deadline):
            trigger(generation, deadline)
            self.triggered.set()
        self.bridge.trigger = fire
        self.elapsed = 0
        self.controller.ticks_us = lambda: self.elapsed

        def advance(us):
            # This is a framing test, not a host scheduling/timing test. Let
            # healthy handshakes complete before advancing simulated time.
            if self.fault in ('normal', 'byte-fragments', 'short-writes', 'duplicate'):
                if not self.triggered.wait(5):
                    raise AssertionError('host did not trigger the healthy fixture')
                self.elapsed += us
                self.device.tt.uio_out.value |= 4
            else:
                self.elapsed += 10000
        self.controller.sleep_us = advance
        monitor = self.controller.monitor

        def monitored():
            result = monitor()
            self.monitor_end = dict(result=result,
                global_actions=list(self.device.global_actions),
                peer_running=self.device.running[1],
                pico_drive=self.device.tt.uio_oe_pico.value)
            return result
        self.controller.monitor = monitored
        self.master, self.slave = pty.openpty()
        self.board = host.BoardSerial(os.ttyname(self.slave))
        self.pending = b''
        self.partial_arm = False
        self.thread = threading.Thread(target=self.serve, daemon=True)

    def readline(self):
        while b'\n' not in self.pending:
            if not select.select([self.master], [], [], 6)[0]:
                raise TimeoutError('test peer received no complete request')
            part = os.read(self.master, 4096)
            if not part:
                return ''
            self.pending += part
        line, self.pending = self.pending.split(b'\n', 1)
        request = json.loads(line)
        self.requests.append(request)
        return line.decode() + '\n'

    def write(self, text):
        arm = self.partial_arm
        if not arm:
            response = json.loads(text)
            self.replies.append(response)
            arm = response.get('result', {}).get('state') == 'armed'
        if arm and self.fault == 'short-writes':
            part = text[:7]
            self.partial_arm = len(part) < len(text)
            return os.write(self.master, part.encode())
        if arm and self.fault == 'zero-write':
            return 0
        if arm and self.fault == 'drop':
            return len(text)  # Adapter hides the loss, as USB stdout may do.
        if arm and self.fault == 'truncate':
            os.write(self.master, text[:len(text)//2].encode())
            return len(text)
        if arm and self.fault == 'duplicate':
            os.write(self.master, (text + text).encode())
            return len(text)
        if arm and self.fault == 'stale-id':
            response['id'] -= 1
            os.write(self.master, (json.dumps(response) + '\n').encode())
            return len(text)
        if self.fault == 'byte-fragments':
            for byte in text.encode():
                os.write(self.master, bytes((byte,)))
            return len(text)
        return os.write(self.master, text.encode())

    def flush(self):
        pass

    def serve(self):
        try:
            run_server(self.controller, self, self)
        except BaseException as error:
            self.errors.append(error)

    def run(self):
        self.thread.start()
        try:
            return host.run(self.board, self.bridge, self.observer, self.clock,
                board_identity=self.controller.board_identity,
                hardware_profile='flex-v3', pin_mapping=[0, 1, 2, 3], writable_mask=4)
        finally:
            self.thread.join(timeout=7)
            self.board.close()
            os.close(self.slave)
            os.close(self.master)
            if self.thread.is_alive():
                raise AssertionError('controller server did not terminate')


class ControllerSerialIntegrationTests(unittest.TestCase):
    def assert_closed(self, trial):
        self.assertTrue(trial.controller.finished)
        self.assertFalse(trial.controller.prepared)
        self.assertFalse(trial.controller._link.valid)
        self.assertIsNone(trial.controller.image)
        self.assertEqual(trial.device.tt.uio_oe_pico.value, 0)
        self.assertEqual(trial.device.global_actions,
            [('reset', True), ('clock-stop',), ('clock-ownership', True), ('clock', 0)])

    def test_complete_and_fragmented_replies_finish_one_valid_trial(self):
        for fault in ('normal', 'byte-fragments', 'short-writes'):
            with self.subTest(transport=fault):
                trial = SerialTrial(fault)
                result = trial.run()
                self.assertTrue(result['fixture_valid'], result)
                self.assertEqual(result['rising_notifications'], 1)
                self.assertEqual([r['op'] for r in trial.requests], ['describe', 'arm', 'finish'])
                self.assertEqual(trial.errors, [])
                self.assertTrue(trial.monitor_end['result']['event_seen'])
                self.assertEqual(trial.monitor_end['global_actions'], [])
                self.assertTrue(trial.monitor_end['peer_running'])
                self.assert_closed(trial)

    def test_hidden_arm_reply_loss_never_triggers_or_accepts_trial(self):
        for fault in ('drop', 'truncate', 'stale-id'):
            with self.subTest(transport=fault):
                trial = SerialTrial(fault)
                result = trial.run()
                self.assertFalse(result['fixture_valid'], result)
                self.assertEqual(trial.bridge.calls, [])
                self.assertNotIn('rising_notifications', result)
                self.assertEqual([r['op'] for r in trial.requests], ['describe', 'arm', 'close'])
                self.assertEqual(trial.errors, [])
                self.assertEqual(trial.monitor_end['result']['state'], 'invalid')
                self.assertIn('50 ms', trial.monitor_end['result']['error'])
                # Monitor invalidation preserves the peer clock; only explicit
                # CLOSE owns the later reset/clock shutdown sequence.
                self.assertEqual(trial.monitor_end['global_actions'], [])
                self.assertTrue(trial.monitor_end['peer_running'])
                self.assertEqual(trial.monitor_end['pico_drive'], 0)
                self.assert_closed(trial)

    def test_duplicate_arm_reply_cannot_substitute_for_finish_receipt(self):
        trial = SerialTrial('duplicate')
        result = trial.run()
        self.assertFalse(result['fixture_valid'], result)
        self.assertIn('mismatched response', result['fixture_error'])
        self.assertNotIn('rising_notifications', result)
        self.assertEqual(len(trial.bridge.calls), 1)
        self.assertEqual(trial.errors, [])
        self.assert_closed(trial)

    def test_visible_zero_write_closes_before_monitoring(self):
        trial = SerialTrial('zero-write')
        result = trial.run()
        self.assertFalse(result['fixture_valid'], result)
        self.assertEqual(trial.bridge.calls, [])
        self.assertIsNone(trial.monitor_end)
        self.assertEqual(len(trial.errors), 1)
        self.assertIsInstance(trial.errors[0], LoaderError)
        self.assertIn('invalid character count', str(trial.errors[0]))
        self.assert_closed(trial)


if __name__ == '__main__':
    unittest.main()
