"""Reject incompatible GPIO timestamp clocks before acquiring any pins."""
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from experiments.linux_host_bridge import host


class GPIOClockTests(unittest.TestCase):
    def test_modern_upstream_version_contract(self):
        for release in ('5.7', '5.7.0-rc1', '5.13.0-rc1', '6.12.34+rpt-rpi-v8', '10.1.0'):
            with self.subTest(release=release):
                result = host.gpio_timestamp_contract(SimpleNamespace(sysname='Linux', release=release))
                self.assertEqual(result['gpio_event_clock'], 'CLOCK_MONOTONIC')
                self.assertEqual(result['kernel_release'], release)

    def test_older_unrecognized_and_non_linux_hosts_are_rejected(self):
        for system, release in (('Linux', '5.6.19'), ('Linux', '4.19.300'),
                                ('Linux', '5.7custom'), ('Linux', 'unknown'),
                                ('Darwin', '25.0.0')):
            with self.subTest(system=system, release=release):
                with self.assertRaisesRegex(RuntimeError, 'Linux 5.7 or newer'):
                    host.gpio_timestamp_contract(SimpleNamespace(sysname=system, release=release))

    def test_direct_observer_refuses_old_kernel_before_opening_devices(self):
        with patch.object(host.os, 'uname', return_value=SimpleNamespace(sysname='Linux', release='5.4.0')), \
             patch.object(host.os, 'open') as opened:
            with self.assertRaisesRegex(RuntimeError, 'Linux 5.7 or newer'):
                host.GPIOObserver('/dev/gpiochip0')
            opened.assert_not_called()


if __name__ == '__main__':
    unittest.main()
