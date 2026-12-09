# SPDX-License-Identifier: Apache-2.0
"""Failures after START must not leave an accepted controller session."""
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from experiments.controller_lifecycle.probe import Transport, controller
import continuous
from loader import LoaderError


class FailingRead:
    """Keep command ACKs usable; fail the direct board read after START."""
    def __init__(self, device, value, error):
        self.device, self._value, self.error = device, value, error

    @property
    def value(self):
        if self.device.running[0]:
            raise self.error
        return self._value

    @value.setter
    def value(self, value):
        self._value = value


class ControllerArmFailureTests(unittest.TestCase):
    def fixture(self):
        device = Transport()
        loader = controller(device)
        loader.replace([0xB004, 0x1004, 0x3002])
        return loader, device

    def fail_read(self, loader, device, port, error):
        old_value = getattr(loader.tt, port).value
        setattr(loader.tt, port, FailingRead(device, old_value, error))

    def assert_failed(self, loader, device):
        self.assertFalse(loader.prepared)
        self.assertFalse(loader._link.valid)
        self.assertIsNone(loader.image)
        self.assertIsNone(loader.event)
        self.assertEqual(device.tt.uio_oe_pico.writes, [0])
        self.assertEqual(device.global_actions, [])
        self.assertTrue(device.running[1])
        self.assertEqual(device.mem[1], [0x2222])
        # Recovery invalidates the controller, not the shared chip. Do not
        # claim it stopped the selected engine or a running peer.
        self.assertTrue(device.running[0])
        calls = len(device.calls)
        with self.assertRaises(LoaderError):
            loader.arm()
        with self.assertRaises(LoaderError):
            loader.describe()
        self.assertEqual(len(device.calls), calls)

    def test_post_start_reads_invalidate_on_errors_and_interruptions(self):
        for port in ('uo_out', 'uio_out'):
            for kind in (OSError, MemoryError, KeyboardInterrupt, SystemExit):
                with self.subTest(port=port, exception=kind.__name__):
                    loader, device = self.fixture()
                    original = kind('post-START read failed')
                    self.fail_read(loader, device, port, original)
                    expected = LoaderError if isinstance(original, Exception) else kind
                    with self.assertRaises(expected) as caught:
                        loader.arm()
                    if not isinstance(original, Exception):
                        self.assertIs(caught.exception, original)
                    self.assert_failed(loader, device)

    def test_receipt_allocation_failure_invalidates_after_start(self):
        for fail_at in (1, 2):
            with self.subTest(allocation=fail_at):
                loader, device = self.fixture()
                calls = []
                def allocate(*args, **kwargs):
                    calls.append(True)
                    if len(calls) == fail_at:
                        raise MemoryError('ARM receipt allocation failed')
                    return dict(*args, **kwargs)
                # There are two dict allocations in the final ARM receipt.
                # Inject the allocation boundary without exhausting the host.
                with patch.object(continuous, 'dict', allocate, create=True):
                    with self.assertRaisesRegex(LoaderError, 'receipt allocation'):
                        loader.arm()
                self.assertEqual(len(calls), fail_at)
                self.assert_failed(loader, device)

    def test_cleanup_failure_remains_reported(self):
        loader, device = self.fixture()
        self.fail_read(loader, device, 'uo_out', OSError('status unavailable'))
        class Release:
            @property
            def value(self): return 0
            @value.setter
            def value(self, value): raise OSError('Pico release unavailable')
        loader.tt.uio_oe_pico = Release()
        with self.assertRaises(LoaderError) as caught:
            loader.arm()
        self.assertIn('status unavailable', str(caught.exception))
        self.assertIn('Pico release unavailable', str(caught.exception))
        self.assertFalse(loader.prepared)
        self.assertFalse(loader._link.valid)
        self.assertIsNone(loader.image)
        self.assertEqual(device.global_actions, [])

    def test_primary_interrupt_survives_cleanup_interrupt(self):
        loader, device = self.fixture()
        original = KeyboardInterrupt('ARM interrupted')
        self.fail_read(loader, device, 'uo_out', original)
        class Release:
            @property
            def value(self): return 0
            @value.setter
            def value(self, value): raise SystemExit('cleanup interrupted')
        loader.tt.uio_oe_pico = Release()
        with self.assertRaises(KeyboardInterrupt) as caught:
            loader.arm()
        self.assertIs(caught.exception, original)
        self.assertFalse(loader.prepared)
        self.assertFalse(loader._link.valid)
        self.assertIsNone(loader.image)
        self.assertEqual(device.global_actions, [])

    def test_server_reports_failure_without_monitoring_or_stale_receipt(self):
        loader, device = self.fixture()
        self.fail_read(loader, device, 'uo_out', OSError('status unavailable'))
        loader.monitor = Mock()
        requests, snapshots, output = [], [], io.StringIO()
        def read():
            if not requests:
                requests.append(True)
                return '{"id":1,"op":"arm"}\n'
            self.assert_failed(loader, device)
            snapshots.append(True)
            return ''  # Normal EOF owns the subsequent global close.
        continuous.run_server(loader, SimpleNamespace(readline=read), output)
        response, = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertIs(response['ok'], False)
        self.assertIs(response['global_reset_issued'], False)
        self.assertIn('status unavailable', response['error'])
        self.assertNotIn('result', response)
        self.assertEqual(snapshots, [True])
        loader.monitor.assert_not_called()

    def test_success_preserves_valid_session_and_starts_local_monitor(self):
        loader, device = self.fixture()
        loader.monitor = Mock()
        output = io.StringIO()
        def read():
            if loader.armed_at is None:
                return '{"id":1,"op":"arm"}\n'
            self.assertTrue(loader.prepared)
            self.assertTrue(loader._link.valid)
            self.assertIsNotNone(loader.image)
            self.assertEqual(device.running, [True, True])
            self.assertEqual(device.global_actions, [])
            return ''
        continuous.run_server(loader, SimpleNamespace(readline=read), output)
        response = json.loads(output.getvalue())
        self.assertIs(response['ok'], True)
        self.assertEqual(response['result']['state'], 'armed')
        self.assertEqual(response['result']['program_word_count'], 3)
        self.assertIs(response['result']['event_seen'], False)
        loader.monitor.assert_called_once_with()

    def test_server_envelope_allocation_failure_invalidates_successful_arm(self):
        loader, device = self.fixture()
        loader.monitor = Mock()
        output, requests, allocations = io.StringIO(), [], []
        def read():
            if not requests:
                requests.append(True)
                return '{"id":1,"op":"arm"}\n'
            self.assert_failed(loader, device)
            return ''
        def allocate(*args, **kwargs):
            allocations.append(True)
            if len(allocations) == 3:
                raise MemoryError('ARM response envelope allocation failed')
            return dict(*args, **kwargs)
        with patch.object(continuous, 'dict', allocate, create=True):
            continuous.run_server(loader, SimpleNamespace(readline=read), output)
        response = json.loads(output.getvalue())
        self.assertIs(response['ok'], False)
        self.assertIs(response['global_reset_issued'], False)
        self.assertIn('response envelope allocation', response['error'])
        self.assertNotIn('result', response)
        loader.monitor.assert_not_called()


if __name__ == '__main__':
    unittest.main()
