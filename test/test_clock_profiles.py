# SPDX-License-Identifier: Apache-2.0
"""Timing identity and active-window boundaries without hardware or VM I/O."""
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'demo/asic-bringup'), str(ROOT / 'demo/asic-startup')]
import clock_profiles as clocks
from continuous import ContinuousLoader, run_server
from loader import Loader, LoaderError
from experiments.controller_lifecycle.probe import Transport, controller


class ProfileTests(unittest.TestCase):
    def test_default_and_experimental_windows_precede_watchdog(self):
        for name, frequency, window, watchdog in [
            (clocks.DEFAULT, 20_000_000, 50_000, 52_416),
            (clocks.EXPERIMENTAL, 40_000_000, 24_000, 26_208),
            (clocks.SIMULATION, 50_000_000, 19_000, 20_966),
        ]:
            timing = clocks.profile(name)
            self.assertEqual(timing['frequency_hz'], frequency)
            self.assertEqual(timing['active_limit_us'], window)
            self.assertEqual(timing['watchdog_us'], watchdog)
            self.assertLess(window, watchdog)
            self.assertEqual(timing['core_period_ns'] * frequency, 1_000_000_000)
            # The peer stays at 156250 baud across all supported test clocks.
            self.assertEqual(timing['peer_uart_period_clocks'] * 1_000_000_000 // frequency, 6400)

    def test_cycle_conversion_ceiling_and_minimum_preserve_default(self):
        for count in (0, 1, 39, 40, 41, 79, 80, 81, 100, 200, 1_048_320):
            self.assertEqual(clocks.clock_sleep_us(count), max(2, (count + 19) // 20))
            self.assertEqual(clocks.clock_sleep_us(count, clocks.EXPERIMENTAL), max(2, (count + 39) // 40))
        for count in (True, 40.0, '40', -1, None):
            with self.assertRaises(ValueError):
                clocks.clock_sleep_us(count)

    def test_names_and_identity_fields_are_strict(self):
        for name in ('40', 40_000_000, None, True, '', 'supported-40mhz-v1'):
            with self.assertRaises(ValueError):
                clocks.profile(name)
        for name in clocks.NAMES:
            good = clocks.identity(name)
            self.assertEqual(clocks.validate_identity(good, name), good)
            for key in good:
                for value in (None, True, 40_000_000.0, '24000'):
                    bad = dict(good, **{key: value})
                    with self.assertRaises(ValueError):
                        clocks.validate_identity(bad, name, allow_legacy=True)
            opposite = clocks.EXPERIMENTAL if name == clocks.DEFAULT else clocks.DEFAULT
            with self.assertRaises(ValueError):
                clocks.validate_identity(clocks.identity(opposite), name, allow_legacy=True)
        for receipt in (None, [], '40 MHz'):
            with self.assertRaises(ValueError):
                clocks.validate_identity(receipt)

    def test_only_old_default_receipts_may_omit_optional_identity(self):
        clocks.validate_identity({'frequency_hz': 20_000_000}, allow_legacy=True)
        with self.assertRaises(ValueError):
            clocks.validate_identity({'frequency_hz': 40_000_000}, clocks.EXPERIMENTAL, allow_legacy=True)
        with self.assertRaises(ValueError):
            clocks.validate_identity({'frequency_hz': 20_000_000})


class ControllerProfileTests(unittest.TestCase):
    def fixture(self, name=clocks.EXPERIMENTAL):
        device = Transport()
        loader = controller(device)
        timing = clocks.profile(name)
        loader.clock_profile = name
        for key in ('frequency_hz', 'active_limit_us', 'clocks_per_us'):
            setattr(loader, key, timing[key])
        loader.phase = 'continuous'
        loader.replace([0xB004, 0x1004, 0x3002])
        return loader, device

    def test_bad_opt_in_refuses_before_any_startup_io(self):
        with patch.object(Loader, '__init__') as base:
            for name, hardware in [(clocks.SIMULATION, 'flex-quad-512'),
                                   (clocks.DEFAULT, 'flex-quad-wide-v1'),
                                   (clocks.EXPERIMENTAL, 'flex-quad-wide-v1'),
                                   (clocks.EXPERIMENTAL, 'legacy-v1'),
                                   (clocks.EXPERIMENTAL, 'flex-v2'), ('typo', 'flex-v3')]:
                with self.assertRaises(LoaderError):
                    ContinuousLoader(None, None, None, None, None, None,
                                     clock_profile=name, hardware_profile=hardware)
            base.assert_not_called()

    def test_advance_uses_selected_cycle_conversion(self):
        for name in clocks.NAMES:
            loader, _ = self.fixture(name)
            waited = []
            loader.sleep_us = waited.append
            for count in (40, 80, 81, 200):
                loader._advance(count)
            self.assertEqual(waited, [clocks.clock_sleep_us(n, name) for n in (40, 80, 81, 200)])

    def test_40mhz_arm_requires_matching_tuple_before_transport_io(self):
        requests = [{}, clocks.identity(clocks.DEFAULT)]
        requests += [dict(clocks.identity(clocks.EXPERIMENTAL), **{key: value})
                     for key, value in [('frequency_hz', 40_000_000.0),
                                        ('active_limit_us', 50_000), ('clock_profile', None)]]
        for request in requests:
            loader, device = self.fixture()
            count = len(device.calls)
            with self.assertRaisesRegex(LoaderError, 'identity mismatch'):
                loader.arm(**request)
            self.assertEqual(len(device.calls), count)
            self.assertIsNone(loader.armed_at)
            self.assertFalse(device.running[0])
        loader, device = self.fixture()
        result = loader.arm(**clocks.identity(clocks.EXPERIMENTAL))
        self.assertTrue(device.running[0])
        clocks.validate_identity(result, clocks.EXPERIMENTAL)
        clocks.validate_identity(loader.describe(), clocks.EXPERIMENTAL)

    def test_changed_local_timing_cannot_issue_a_matching_receipt(self):
        for key, value in [('frequency_hz', 20_000_000), ('active_limit_us', 50_000),
                           ('clocks_per_us', 20)]:
            loader, device = self.fixture()
            setattr(loader, key, value)
            count = len(device.calls)
            with self.assertRaisesRegex(LoaderError, 'configuration changed'):
                loader.arm(**clocks.identity(clocks.EXPERIMENTAL))
            self.assertEqual(len(device.calls), count)

    def test_default_no_argument_arm_remains_accepted(self):
        loader, _ = self.fixture(clocks.DEFAULT)
        clocks.validate_identity(loader.arm(), clocks.DEFAULT)

    def test_observation_deadline_is_strict_even_when_p2_is_high(self):
        for name, deadline in [(clocks.DEFAULT, 50_000), (clocks.EXPERIMENTAL, 24_000)]:
            for elapsed, high, accepted in [(deadline - 1, True, True),
                                             (deadline, True, False),
                                             (deadline, False, False),
                                             (26_208 if deadline == 24_000 else 52_416, True, False)]:
                with self.subTest(profile=name, elapsed=elapsed, high=high):
                    loader, _ = self.fixture(name)
                    loader.arm(**clocks.identity(name))
                    loader.ticks_us = lambda: elapsed
                    loader.tt.uio_out.value = 4 if high else 0
                    if accepted:
                        self.assertTrue(loader.poll()['event_seen'])
                    else:
                        with self.assertRaisesRegex(LoaderError, 'deadline'):
                            loader.poll()
                        self.assertIsNone(loader.event)

    def test_json_arm_forwards_explicit_identity_before_monitoring(self):
        loader, _ = self.fixture()
        monitored = []
        loader.monitor = lambda: monitored.append(True)
        loader.close = lambda: None
        request = dict(id=1, op='arm', **clocks.identity(clocks.EXPERIMENTAL))
        output = io.StringIO()
        run_server(loader, io.StringIO(json.dumps(request) + '\n'), output)
        response = json.loads(output.getvalue())
        self.assertTrue(response['ok'], response)
        clocks.validate_identity(response['result'], clocks.EXPERIMENTAL)
        self.assertEqual(monitored, [True])


if __name__ == '__main__':
    unittest.main()
