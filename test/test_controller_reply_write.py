# SPDX-License-Identifier: Apache-2.0
"""A counted ARM reply must be complete before local monitoring starts."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experiments.controller_lifecycle.probe import Transport, controller
from continuous import _ascii_json, run_server
from loader import LoaderError


class ControllerReplyWriteTests(unittest.TestCase):
    def fixture(self):
        device = Transport()
        loader = controller(device)
        loader.replace([0xB004, 0x1004, 0x3002])
        self.loader, self.device = loader, device
        self.fragments, self.order = [], []
        self.monitors = 0
        requests = iter(['{"id":1,"op":"arm"}\n', ''])
        self.input = SimpleNamespace(readline=lambda: next(requests))

        def monitor():
            self.monitors += 1
            self.assertTrue(loader.prepared)
            self.assertEqual(device.global_actions, [])
            response = json.loads(''.join(self.fragments))
            self.assertEqual(response['id'], 1)
            self.assertIs(response['ok'], True)
            self.assertEqual(response['result']['state'], 'armed')
            self.assertTrue(''.join(self.fragments).endswith('\n'))
            self.order.append('monitor')
        loader.monitor = monitor

    def assert_shutdown(self):
        self.assertEqual(self.monitors, 0)
        self.assertTrue(self.loader.finished)
        self.assertFalse(self.loader.prepared)
        self.assertFalse(self.loader._link.valid)
        self.assertIsNone(self.loader.image)
        self.assertIsNone(self.loader.event)
        self.assertIsNone(self.loader.armed_at)
        self.assertEqual(self.device.global_actions, [
            ('reset', True), ('clock-stop',), ('clock-ownership', True), ('clock', 0)])
        self.assertEqual(self.device.tt.uio_oe_pico.writes, [0])

    def test_complete_and_short_writes_precede_flush_and_monitor(self):
        for chunk in (1, 7, 10000):
            with self.subTest(chunk=chunk):
                self.fixture()
                def write(text):
                    accepted = min(chunk, len(text))
                    self.fragments.append(text[:accepted])
                    self.order.append('write')
                    return accepted
                stream = SimpleNamespace(write=write, flush=lambda: self.order.append('flush'))
                run_server(self.loader, self.input, stream)
                self.assertEqual(self.monitors, 1)
                self.assertEqual(self.order[-2:], ['flush', 'monitor'])
                self.assertEqual(''.join(self.fragments).count('\n'), 1)

    def test_none_return_adapter_accepts_all_text_without_flush_method(self):
        self.fixture()
        run_server(self.loader, self.input, SimpleNamespace(write=self.fragments.append))
        self.assertEqual(self.monitors, 1)

    def test_partial_then_none_accepts_only_remaining_text(self):
        self.fixture()
        def write(text):
            if not self.fragments:
                self.fragments.append(text[:3])
                return 3
            self.fragments.append(text)
            return None
        run_server(self.loader, self.input, SimpleNamespace(write=write))
        self.assertEqual(self.monitors, 1)
        self.assertEqual(len(self.fragments), 2)

    def test_unicode_identity_survives_byte_counted_full_and_partial_writes(self):
        original_dumps = json.dumps
        for identity in ('caf\u00e9', '\u6e29\u5ea6 \U0001f321 \U0001f680', 'quote" slash\\ caf\u00e9'):
            for chunk in (1, 7, 10000):
                with self.subTest(identity=identity, chunk=chunk):
                    self.fixture()
                    self.loader.board_identity = identity
                    def write(text):
                        # MicroPython text stdout reports UTF-8 bytes. ASCII
                        # escaping also keeps a short write from splitting one.
                        encoded = text.encode('ascii')
                        accepted = min(chunk, len(encoded))
                        self.fragments.append(encoded[:accepted].decode('ascii'))
                        return accepted
                    with patch.object(json, 'dumps', side_effect=lambda value:
                                      original_dumps(value, ensure_ascii=False)):
                        run_server(self.loader, self.input, SimpleNamespace(write=write))
                    self.assertEqual(self.monitors, 1)
                    self.assertEqual(json.loads(''.join(self.fragments))['result']['board_identity'], identity)

    def test_ascii_json_keeps_ascii_object_and_encodes_surrogate_pairs(self):
        text = '{"escaped":"\\u00e9","ascii":"ready"}'
        self.assertIs(_ascii_json(text), text)
        value = {'names': ['caf\u00e9', '\U0001f680', '\U0010ffff'], '\u6e29': '\u5ea6'}
        escaped = _ascii_json(json.dumps(value, ensure_ascii=False))
        self.assertEqual(json.loads(escaped), value)
        self.assertIn('\\ud83d\\ude80', escaped)
        self.assertIn('\\udbff\\udfff', escaped)
        self.assertTrue(escaped.isascii())

    def test_invalid_write_counts_close_without_monitoring(self):
        for value in (0, -1, True, False, 1.0, '1', 100000):
            with self.subTest(value=value):
                self.fixture()
                writes, flushes = [], []
                def write(text):
                    writes.append(text)
                    return value
                stream = SimpleNamespace(write=write, flush=lambda: flushes.append(True))
                with self.assertRaisesRegex(LoaderError, 'invalid character count'):
                    run_server(self.loader, self.input, stream)
                self.assertEqual(len(writes), 1)
                self.assertEqual(flushes, [])
                self.assert_shutdown()

    def test_zero_after_partial_reply_does_not_loop_or_monitor(self):
        self.fixture()
        calls = []
        def write(text):
            calls.append(text)
            if len(calls) == 1:
                self.fragments.append(text[:7])
                return 7
            return 0
        with self.assertRaisesRegex(LoaderError, 'invalid character count'):
            run_server(self.loader, self.input, SimpleNamespace(write=write))
        self.assertEqual(calls[1], calls[0][7:])
        self.assertEqual(len(calls), 2)
        self.assert_shutdown()

    def test_partial_reply_exception_preserves_error_and_closes(self):
        for kind in (OSError, MemoryError, KeyboardInterrupt, SystemExit):
            with self.subTest(exception=kind.__name__):
                self.fixture()
                original = kind('reply interrupted')
                def write(text):
                    if not self.fragments:
                        self.fragments.append(text[:7])
                        return 7
                    raise original
                with self.assertRaises(kind) as caught:
                    run_server(self.loader, self.input, SimpleNamespace(write=write))
                self.assertIs(caught.exception, original)
                self.assert_shutdown()

    def test_flush_failure_prevents_monitoring_after_complete_write(self):
        for kind in (OSError, KeyboardInterrupt):
            with self.subTest(exception=kind.__name__):
                self.fixture()
                original = kind('flush failed')
                def write(text):
                    self.fragments.append(text)
                    return len(text)
                def flush():
                    raise original
                with self.assertRaises(kind) as caught:
                    run_server(self.loader, self.input, SimpleNamespace(write=write, flush=flush))
                self.assertIs(caught.exception, original)
                self.assertTrue(''.join(self.fragments).endswith('\n'))
                self.assert_shutdown()


if __name__ == '__main__':
    unittest.main()
