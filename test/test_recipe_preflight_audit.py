# SPDX-License-Identifier: Apache-2.0
"""Focused oracle checks, independent of compiler and traffic generator."""
import copy
import unittest

from experiments.recipe_preflight.audit import (
    expected_specs, first_window, lifetime_identity, normalize_expected, public_rows,
)


def transfer(address=32, pointer=14, count=2, begin=100, ending="stop"):
    """Hand-built decoded wire records for testing transaction interpretation."""
    write = dict(bytes=[address << 1, pointer], acks=[0, 0], terminated_by="restart",
                 begin_ps=begin, end_ps=begin + 100)
    read = dict(bytes=[address << 1 | 1] + [0] * count, acks=[0] * count + [1],
                terminated_by=ending, begin_ps=begin + 100, end_ps=begin + 1000,
                pulses=[dict(rise_ps=begin + 200 + i * 20, fall_ps=begin + 210 + i * 20)
                        for i in range(9 * (count + 1))])
    return [write, read]


class RecipePreflightAuditTest(unittest.TestCase):
    def recipe(self, byte=1, edge=3):
        return dict(address=32, pointer=14, data_byte=byte, fall_in_byte=edge)

    def test_candidate_raw_ports_require_selected_bank_and_new_status(self):
        for engine in (0, 1):
            shift = 4 * engine
            row = dict(t_ps=0, sda=1, scl=1, event=0, irq_n=1,
                       stimulus_drive=11, output_mask=4, output_value=0,
                       ui_in=engine << 3, uio_in=11 << shift, uo_out=0x20,
                       uio_out=0, uio_oe=4 << shift, rst_n=1, ena=1, host=0)
            self.assertEqual(public_rows([row], "flex-v2", engine), set())
            for value in (0x10, 0xA0, 0x40):
                self.assertIn("engine_not_running_or_faulted",
                              public_rows([dict(row, uo_out=value)], "flex-v2", engine))
            with self.assertRaises(ValueError):
                public_rows([dict(row, ui_in=(1-engine) << 3)], "flex-v2", engine)
            with self.assertRaises(ValueError):
                public_rows([dict(row, uio_in=11 << (4*(1-engine)))], "flex-v2", engine)
            self.assertIn("undeclared_pin_ownership", public_rows(
                [dict(row, uio_oe=(4 << shift) | (1 << (4*(1-engine))))], "flex-v2", engine))

    def test_exact_declared_matrix(self):
        cases = expected_specs()
        self.assertEqual(len(cases), 120)
        self.assertEqual(len({c["id"] for c in cases}), 120)
        self.assertEqual(sum(c["family"] == "robust" for c in cases), 84)
        self.assertEqual(sum(c["family"] == "lifetime" for c in cases), 36)
        self.assertEqual({c["phase_ps"] for c in cases}, {0, 25000, 37500})

    def test_boolean_and_coerced_recipe_values_rejected(self):
        for field in self.recipe():
            for bad in (True, False, "1", 1.0, None):
                recipe = self.recipe()
                recipe[field] = bad
                with self.subTest(field=field, value=bad), self.assertRaises(ValueError):
                    normalize_expected(recipe)

    def test_explicit_public_contract(self):
        normalized = normalize_expected(self.recipe())
        self.assertEqual(normalized, dict(self.recipe(), id="user", output_pin=2, output_level=1))
        with self.assertRaises(ValueError):
            normalize_expected(dict(normalized, output_pin=3))
        with self.assertRaises(ValueError):
            normalize_expected(dict(normalized, output_level=True))
        with self.assertRaises(ValueError):
            normalize_expected(dict(normalized, pointer=256))
        with self.assertRaises(ValueError):
            normalize_expected(dict(normalized, address=0))

    def test_exact_selected_fall_window_including_eighth_bit(self):
        frames = transfer()
        for byte, edge in ((0, 1), (0, 8), (1, 1), (1, 8)):
            pulse = 9 + byte * 9 + edge - 1
            self.assertEqual(first_window(frames, self.recipe(byte, edge)),
                [frames[1]["pulses"][pulse]["fall_ps"], frames[1]["pulses"][pulse + 1]["rise_ps"]])

    def test_byte_zero_uses_first_short_read_not_later_target(self):
        first = transfer(count=1)
        later = transfer(begin=2000)
        self.assertEqual(first_window(first + later, self.recipe(0)), first_window(first, self.recipe(0)))
        self.assertNotEqual(first_window(first + later, self.recipe(0)), first_window(later, self.recipe(0)))

    def test_byte_one_waits_past_nack_for_new_qualified_transaction(self):
        first = transfer(count=1)
        unrelated = transfer(address=34, begin=2000)
        later = transfer(begin=4000)
        self.assertIsNone(first_window(first, self.recipe()))
        self.assertIsNone(first_window(first + unrelated, self.recipe()))
        self.assertEqual(first_window(first + unrelated + later, self.recipe()), first_window(later, self.recipe()))

    def test_header_ack_and_data_ack_required(self):
        for frame_index, ack_index in ((0, 0), (0, 1), (1, 0), (1, 1)):
            frames = transfer()
            frames[frame_index]["acks"][ack_index] = 1
            self.assertIsNone(first_window(frames, self.recipe()))

    def test_stop_does_not_qualify_separate_read(self):
        frames = transfer()
        frames[0]["terminated_by"] = "stop"
        self.assertIsNone(first_window(frames, self.recipe()))

    def test_wrong_address_or_pointer_does_not_qualify(self):
        self.assertIsNone(first_window(transfer(address=34), self.recipe()))
        self.assertIsNone(first_window(transfer(pointer=15), self.recipe()))
        frames = transfer()
        frames[1]["bytes"][0] = 69
        self.assertIsNone(first_window(frames, self.recipe()))

    def test_lifetime_identity_rejects_missing_nack_and_wrong_second_address(self):
        frames = transfer(count=1) + transfer(address=34, begin=2000)
        lifetime_identity(frames, self.recipe(), "short_unrelated_stop")
        bad = copy.deepcopy(frames)
        bad[1]["acks"][-1] = 0
        with self.assertRaises(ValueError):
            lifetime_identity(bad, self.recipe(), "short_unrelated_stop")
        with self.assertRaises(ValueError):
            lifetime_identity(frames, self.recipe(), "short_target_stop")


if __name__ == "__main__":
    unittest.main()
