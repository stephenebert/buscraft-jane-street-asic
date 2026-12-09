"""Frame-image and API contracts; public-pin behavior is checked separately."""

import unittest

from experiments.max31855.program import assembled_program, spi_sensor_program
from tools.hardware_profile import ROUTING
from tools.protocol_program import validate_words


class Max31855ProgramTests(unittest.TestCase):
    def test_four_literal_bytes_are_loaded_msb_first(self):
        # Independent literal reversal expectations, including a leading zero.
        image = assembled_program(0x0180A65B)
        loads = [image.words[image.labels["byte%d_load" % index]] for index in range(4)]
        self.assertEqual(loads, [0x4080, 0x4001, 0x4065, 0x40DA])
        self.assertEqual(spi_sensor_program(0x0180A65B), image.words)

    def test_boundary_values_fit_and_have_loaded_control_flow(self):
        for raw in (0, 0xFFFFFFFF, 0x80000001, 0xAAAAAAAA, 0x55555555):
            for watchdog in (1, 64, 4095):
                with self.subTest(raw=raw, watchdog=watchdog):
                    image = assembled_program(raw, watchdog)
                    self.assertLessEqual(len(image.words), 128)
                    self.assertEqual(
                        validate_words(image.words, ROUTING, labels=image.labels),
                        image.words,
                    )
                    self.assertEqual(image.words[image.labels["selected_limit"]],
                                     0xE000 | watchdog)

    def test_watchdog_and_output_permissions_are_narrow(self):
        image = assembled_program(0x12345678)
        # Only idle may disarm; selected loops cannot refresh their deadline.
        self.assertEqual([word for word in image.words if word >> 12 == 14],
                         [0xE000, 0xE040])
        self.assertEqual([word for word in image.words if word >> 12 == 11],
                         [0xB000, 0xB001])
        self.assertEqual([word for word in image.words if word >> 12 == 5],
                         [0x5000] * 4)
        self.assertNotIn(0xD000, image.words)  # No in-frame host service.

    def test_active_cs_checks_are_available_to_negative_controls(self):
        image = assembled_program(0x12345678)
        checks = [pc for name, pc in image.labels.items() if name.startswith("active_cs_")]
        self.assertEqual(len(checks), 12)
        # All active checks take CS=high to release at PC zero.
        self.assertTrue(all(image.words[pc] == 0xC180 for pc in checks))

    def test_rejects_invalid_raw_results(self):
        for raw in (-1, 0x100000000, True, False, 0.0, "0", None):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                assembled_program(raw)

    def test_rejects_invalid_watchdogs_and_profiles(self):
        for watchdog in (-1, 0, 4096, True, 64.0, "64", None):
            with self.subTest(watchdog=watchdog), self.assertRaises(ValueError):
                assembled_program(0, watchdog)
        for profile in ("legacy-v1", "flex-v2", "unknown", None):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                assembled_program(0, profile=profile)


if __name__ == "__main__":
    unittest.main()
