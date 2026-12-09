"""Directed causal-bus fixtures checked against the independent passive oracle.

Run from the repository root with:
    python3 -m unittest discover -s experiments -p 'test_i2c_bus.py' -v

The oracle reports normalized ticks. Endpoint logs report physical simulation
ticks, so each oracle event is shifted by that endpoint's filter threshold.
Only recorded bytes and ACKs are compared: the passive observer has no address
policy, no drive intents, and no endpoint STOP-generation state machine.
"""

import itertools
import json
import unittest

try:
    from .i2c_bus import DATA, simulate
    from .i2c_reference import reference
except ImportError:
    from i2c_bus import DATA, simulate
    from i2c_reference import reference


class CausalI2CBusTests(unittest.TestCase):
    def assert_passive_agrees(self, result):
        target_threshold = result["target_threshold"]
        target_oracle = reference(result["raw_changes"], target_threshold)
        target_bytes = [(entry["tick"], entry["value"])
                        for entry in result["target"]["received"]]
        oracle_bytes = [(tick + target_threshold, value)
                        for tick, kind, value in target_oracle["events"]
                        if kind == "byte"]
        self.assertEqual(target_bytes, oracle_bytes)
        target_acks = [(entry["tick"], 0)
                       for entry in result["target"]["events"]
                       if entry["event"] == "ack_ninth_rise"]
        oracle_acks = [(tick + target_threshold, value)
                       for tick, kind, value in target_oracle["events"]
                       if kind == "ack"]
        self.assertEqual(target_acks, oracle_acks)

        controller_threshold = result["controller_threshold"]
        controller_oracle = reference(result["raw_changes"], controller_threshold)
        completed_byte_ticks = [entry["tick"]
                                for entry in result["controller"]["events"]
                                if entry["event"] == "data_rise"
                                and entry["bit_index"] == 8]
        completed_words = [entry["sampled_word"]
                           for entry in result["controller"]["acks"]]
        self.assertEqual(len(completed_byte_ticks), len(completed_words))
        self.assertEqual(
            list(zip(completed_byte_ticks, completed_words)),
            [(tick + controller_threshold, value)
             for tick, kind, value in controller_oracle["events"]
             if kind == "byte"],
        )
        self.assertEqual(
            [(entry["tick"], int(not entry["ack"]))
             for entry in result["controller"]["acks"]],
            [(tick + controller_threshold, value)
             for tick, kind, value in controller_oracle["events"]
             if kind == "ack"],
        )

    def assert_drive_resolution(self, result):
        intents = result["driver_intents"]
        self.assertEqual([entry["tick"] for entry in intents],
                         sorted(entry["tick"] for entry in intents))
        drives = {"controller": [False, False], "target": [False, False],
                  "injector": [False, False]}
        reconstructed = [[0, [1, 1]]]
        for tick, same_tick in itertools.groupby(intents, key=lambda entry: entry["tick"]):
            for entry in same_tick:
                self.assertIn(entry["driver"], drives)
                self.assertIs(type(entry["scl_pull_low"]), bool)
                self.assertIs(type(entry["sda_pull_low"]), bool)
                drives[entry["driver"]] = [entry["scl_pull_low"], entry["sda_pull_low"]]
            resolved = [int(not any(intent[pin] for intent in drives.values()))
                        for pin in (0, 1)]
            if resolved != reconstructed[-1][1]:
                reconstructed.append([tick, resolved])
        self.assertEqual(reconstructed, result["raw_changes"])
        self.assertEqual(reconstructed[-1][1], result["final_bus"])
        self.assertTrue(all(a[0] < b[0]
                            for a, b in zip(reconstructed, reconstructed[1:])))
        self.assertTrue(result["assertions"]["controller_released"])
        self.assertTrue(result["assertions"]["injector_released"])
        self.assertFalse(any(drives["controller"]))
        self.assertFalse(any(drives["injector"]))
        self.assertTrue(all(not entry["sda_pull_low"] for entry in intents
                            if entry["driver"] == "injector"))
        self.assertTrue(all(not entry["scl_pull_low"] for entry in intents
                            if entry["driver"] == "target"))
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_clean_complete_transaction(self):
        result = simulate()
        self.assert_passive_agrees(result)
        self.assert_drive_resolution(result)
        self.assertEqual([entry["value"] for entry in result["target"]["received"]],
                         [0xA0, DATA])
        self.assertEqual(result["target"]["phase"], "idle")
        self.assertEqual(result["target"]["starts"], 1)
        self.assertEqual(result["target"]["stops"], 1)
        self.assertEqual(result["target"]["ack_assertions"], 2)
        self.assertEqual(result["target"]["ack_releases"], 2)
        self.assertEqual(result["final_bus"], [1, 1])
        self.assertIsNone(result["injection"])

    def test_width_sweep_one_through_fifty(self):
        for width in range(1, 51):
            with self.subTest(width=width):
                result = simulate(width)
                self.assert_passive_agrees(result)
                self.assert_drive_resolution(result)
                expected = DATA if width < 5 else (0x05 if width < 7 else 0x02)
                self.assertEqual(
                    [entry["value"] for entry in result["target"]["received"]],
                    [0xA0, expected],
                )
                held = 5 <= width < 7
                self.assertEqual(result["assertions"]["sda_held_after_controller_release"], held)
                self.assertEqual(result["target"]["phase"], "ack_high" if held else "idle")
                self.assertEqual(result["final_bus"], [1, int(not held)])
                interval = result["injection"]
                self.assertEqual(interval["end_tick"] - interval["start_tick"], width)
                self.assertEqual(interval["width_ticks"], width)

    def test_six_tick_fault_is_target_ack_drive(self):
        result = simulate(6)
        self.assertEqual(result["target"]["ack_assertions"], 2)
        self.assertEqual(result["target"]["ack_releases"], 1)
        self.assertEqual(result["target"]["stops"], 0)
        self.assertTrue(result["final_drives"]["target"]["sda_pull_low"])
        self.assertFalse(result["controller"]["acks"][-1]["ack"])
        events = result["target"]["events"]
        data_byte = [event for event in events
                     if event["event"] == "byte" and event["kind"] == "data"][-1]
        ack_assertion = [event for event in events if event["event"] == "ack_asserted"][-1]
        ninth_rise = [event for event in events if event["event"] == "ack_ninth_rise"][-1]
        self.assertLess(data_byte["tick"], ack_assertion["tick"])
        self.assertLess(ack_assertion["tick"], ninth_rise["tick"])
        self.assertGreater(result["elapsed_ticks"], ninth_rise["tick"] + 100)
        target_drive = [event for event in result["driver_intents"]
                        if event["driver"] == "target"][-1]
        self.assertEqual(target_drive["tick"], ack_assertion["tick"])
        self.assertEqual(target_drive["reason"], "ACK after eighth falling edge")

    def test_equal_filters_agree_but_can_receive_corrupted_data(self):
        for threshold in (5, 7):
            for width in range(1, 51):
                with self.subTest(threshold=threshold, width=width):
                    result = simulate(width, threshold, threshold)
                    self.assert_passive_agrees(result)
                    self.assert_drive_resolution(result)
                    self.assertEqual(result["final_bus"], [1, 1])
                    expected = DATA if width < threshold else 0x02
                    self.assertEqual(result["target"]["received"][-1]["value"], expected)
                    self.assertEqual(result["controller"]["acks"][-1]["sampled_word"], expected)

    def test_reversed_and_wide_filter_cases(self):
        # A long pulse may keep observed SCL low across the controller's own
        # scheduled falling edge. It must recognize the already-observed low.
        for controller, target in ((7, 5), (1, 30), (30, 1), (30, 30)):
            for width in (None, 1, 5, 6, 7, 30, 50):
                with self.subTest(controller=controller, target=target, width=width):
                    result = simulate(width, controller, target)
                    self.assert_passive_agrees(result)
                    self.assert_drive_resolution(result)

    def test_rejects_unsupported_parameters(self):
        for value in (True, False, 0, -1, 1.5, 31):
            with self.subTest(threshold=value):
                with self.assertRaises(ValueError):
                    simulate(controller_threshold=value)
                with self.assertRaises(ValueError):
                    simulate(target_threshold=value)
        for value in (True, False, 0, -1, 1.5, 51):
            with self.subTest(width=value):
                with self.assertRaises(ValueError):
                    simulate(value)


if __name__ == "__main__":
    unittest.main()
