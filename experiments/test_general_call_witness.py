"""Causal General Call witness and command-recognition checks."""

import unittest

from causal_frontier import frontier
from causal_population import reference, write_waveform
from general_call_witness import (data_bytes, general_call_fixture,
                                 general_call_step, run_selected)


class GeneralCallWitnessTests(unittest.TestCase):
    def test_clean_and_fault_match_all_three_engines_every_tick(self):
        fixture = general_call_fixture()
        for label in ("clean", "glitched"):
            with self.subTest(label=label):
                bank = run_selected(fixture[label], range(1, 9), reference)
                direct = run_selected(fixture[label], range(1, 9))
                shared = frontier(fixture[label], 8, general_call_step,
                                  fixture["initial"], output_latency=3)
                self.assertEqual(bank["frames"], direct["frames"])
                self.assertEqual(bank["frames"], shared["frames"])
                self.assertEqual(bank["final"], shared["final"])
                self.assertLessEqual(shared["stats"]["peak_regions"], 8)
                if label == "clean":
                    self.assertEqual([data_bytes(s) for s in bank["final"].states],
                                     [(0x06,)] * 8)

    def test_population_byte_is_absent_from_every_singleton(self):
        levels = general_call_fixture()["glitched"]
        population = run_selected(levels, range(1, 9))
        singles = [run_selected(levels, (theta,)) for theta in range(1, 9)]
        observed = [data_bytes(s) for s in population["final"].states]
        singleton = [data_bytes(run["final"].states[i]) for i, run in enumerate(singles)]
        self.assertEqual(observed, [(7,)] * 4 + [(6,)] * 2 + [(4,)] * 2)
        self.assertEqual(singleton, [(7,)] * 4 + [(6,)] * 4)
        self.assertNotIn(4, {b for row in singleton for b in row})
        # Both decode 0x06 alone; this does not imply transaction correctness.
        for theta in (7, 8):
            self.assertEqual(singleton[theta - 1], (6,))
            self.assertEqual(observed[theta - 1], (4,))
        sample, alone = population["frames"][832], singles[6]["frames"][832]
        self.assertEqual(levels[832], (1, 1))
        self.assertEqual(sample.raw, (1, 0))
        self.assertEqual(alone.raw, (1, 1))
        self.assertEqual([i + 1 for i, d in enumerate(sample.drives) if d[1]], [5, 6])
        self.assertEqual((sample.states[6].bits, sample.states[6].value), (7, 2))
        self.assertEqual((alone.states[6].bits, alone.states[6].value), (7, 3))
        # Wrong bytes complete late; neither target emits their ACK before STOP.
        for theta in (7, 8):
            state = population["final"].states[theta - 1]
            self.assertEqual(state.ack_assertions, 1)  # General Call address only.
            self.assertEqual(state.phase, "idle")

    def test_unsupported_second_bytes_never_emit_data_ack(self):
        for command in (0x00, 0x02, 0x08, 0x07, 0x04, 0x06):
            with self.subTest(command=command):
                levels, _ = write_waveform(address=0, data=(command,), phase=15)
                result = run_selected(levels, range(1, 9))
                for state in result["final"].states:
                    self.assertEqual(data_bytes(state), (command,))
                    self.assertEqual(state.ack_assertions,
                                     2 if command in (0x04, 0x06) else 1)

    def test_peer_changes_decoded_byte_and_masks_controller_observed_nack(self):
        fixture = general_call_fixture()
        levels = fixture["glitched"]
        self.assertEqual(fixture["ack_ticks"], (427, 832))
        pair = run_selected(levels, (5, 7))
        self.assertEqual(data_bytes(pair["final"].states[4]), (0x06,))
        self.assertEqual(data_bytes(pair["final"].states[6]), (0x04,))
        for theta in (5, 7):
            alone = run_selected(levels, (theta,))
            self.assertEqual(data_bytes(alone["final"].states[theta - 1]), (0x06,))
            ack_levels = tuple(alone["frames"][tick].raw[1]
                               for tick in fixture["ack_ticks"])
            self.assertEqual(ack_levels, (0, 0) if theta == 5 else (0, 1))
        self.assertEqual(tuple(pair["frames"][tick].raw[1]
                               for tick in fixture["ack_ticks"]), (0, 0))
        self.assertEqual([i + 1 for i, d in enumerate(pair["frames"][832].drives)
                          if d[1]], [5])

    def test_disabled_contexts_never_drive(self):
        levels = general_call_fixture()["glitched"]
        run = run_selected(levels, (7,))
        for frame in run["frames"]:
            for i in range(8):
                if i != 6:
                    self.assertIsNone(frame.states[i])
                    self.assertEqual(frame.commands[i], (0, 0))
                    self.assertEqual(frame.drives[i], (0, 0))


if __name__ == "__main__":
    unittest.main()
