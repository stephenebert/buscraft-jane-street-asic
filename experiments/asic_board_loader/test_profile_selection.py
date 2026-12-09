# SPDX-License-Identifier: Apache-2.0
"""Reject ambiguous board wiring before touching a board object."""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'demo/asic-startup'), str(ROOT / 'demo/asic-bringup')]
from loader import Loader, LoaderError
import startup


class UntouchableBoard:
    def __getattribute__(self, name):
        raise AssertionError('Board accessed before profile validation: ' + name)


class ProfileSelectionTests(unittest.TestCase):
    def test_missing_or_mismatched_profiles_fail_before_io(self):
        declarations = [
            {},
            {'design_profile': 'flex-v3'},
            {'hardware_profile': 'legacy-v1'},
            {'hardware_profile': 'flex-v2'},
            {'hardware_profile': 'flex-v3'},
            {'hardware_profile': 'flex-v3', 'design_profile': 'legacy-v1'},
            {'hardware_profile': 'legacy-v1', 'design_profile': 'flex-v3'},
            {'hardware_profile': 'unknown', 'design_profile': 'unknown'},
        ]
        for declaration in declarations:
            with self.subTest(declaration=declaration, helper='startup'):
                with self.assertRaises(startup.StartupError):
                    startup.prepare(UntouchableBoard(), None, None, **declaration)
            with self.subTest(declaration=declaration, helper='loader'):
                with self.assertRaises(LoaderError):
                    Loader(UntouchableBoard(), None, None,
                           board_identity='simulated profile check', **declaration)

    def test_explicit_profiles_select_their_documented_drive_mask(self):
        spec = importlib.util.spec_from_file_location(
            'startup_api_fixture', ROOT / 'demo/asic-startup/test_startup.py')
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        for profile, expected_mask in [('legacy-v1', 7), ('flex-v2', 0), ('flex-v3', 0)]:
            with self.subTest(profile=profile):
                board = fixture.Board(expected_pico_mask=expected_mask)
                routes = {'pin_mapping': (2, 0, 5, 3), 'writable_mask': 4} if profile == 'flex-v3' else {}
                receipt = fixture.call(board, hardware_profile=profile,
                                       design_profile=profile, **routes)
                self.assertEqual(receipt['hardware_profile'], profile)
                self.assertEqual(board.uio_oe_pico.value, expected_mask)
                if profile != 'legacy-v1':
                    self.assertTrue(all(event['value'] == 0 for event in board.trace
                                        if event['operation'] == 'uio_oe_pico'))


if __name__ == '__main__':
    unittest.main()
