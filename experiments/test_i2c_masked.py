"""Compare nonadjacent membership sharing with both existing host methods."""

import itertools
import random
import unittest

from i2c_agreement import Trace, analyze, fragmentation_trace, signature, write_trace
from i2c_masked import analyze_masked


class MaskedTests(unittest.TestCase):
    def verify(self, changes, maximum):
        masked = analyze_masked(changes, maximum, snapshots=True)
        grouped = analyze(changes, maximum, snapshots=True)
        bank = analyze(changes, maximum, method="bank", snapshots=True)
        self.assertEqual(signature(masked), signature(grouped))
        self.assertEqual(signature(masked), signature(bank))
        self.assertEqual(masked["snapshots"], grouped["snapshots"])
        self.assertEqual(masked["snapshots"], bank["snapshots"])
        self.assertEqual(masked["peak_groups"], grouped["peak_groups"])
        expected_peak = max([1] + [len({state for _, _, state in groups})
                                  for _, groups in grouped["snapshots"]])
        self.assertEqual(masked["peak_states"], expected_peak)
        self.assertEqual(masked["raw_batches"], grouped["raw_batches"])
        return masked

    def test_exhaustive_six_tick_histories(self):
        levels = list(itertools.product((0, 1), repeat=2))
        for sequence in itertools.product(levels, repeat=6):
            self.verify(list(enumerate(sequence)), 4)

    def test_seeded_random_histories(self):
        rng = random.Random(1701)
        for _ in range(500):
            maximum = rng.choice((1, 2, 4, 8, 16, 32, 64))
            tick, changes = 0, []
            for _ in range(rng.randint(10, 70)):
                tick += rng.randint(1, maximum + 2)
                changes.append((tick, (rng.randrange(2), rng.randrange(2))))
            self.verify(changes, maximum)

    def test_idle_and_existing_fixtures(self):
        self.verify([], 64)
        for glitch in (False, True):
            changes, _ = write_trace(64, frames=1, glitch=glitch)
            self.verify(changes, 64)
        for random_widths in (False, True):
            changes, _ = fragmentation_trace(64, repeats=1, random_widths=random_widths)
            self.verify(changes, 64)

    def test_nonadjacent_state_sharing_and_capacity(self):
        changes, _ = fragmentation_trace(64, repeats=1)
        result = self.verify(changes, 64)
        self.assertGreater(result["peak_groups"], result["peak_states"])
        capacity = result["peak_states"]
        self.assertEqual(analyze_masked(changes, 64, capacity=capacity)["status"], "complete")
        self.assertEqual(analyze(changes, 64, capacity=capacity)["status"], "inconclusive")
        limited = analyze_masked(changes, 64, capacity=1)
        self.assertEqual(limited["status"], "inconclusive")
        self.assertGreater(limited["peak_states"], 1)
        self.assertIn("overflow_tick", limited)
        self.assertNotIn("events", limited)

    def test_unequal_emitted_bytes_survive_equal_final_states(self):
        trace = Trace()
        trace.start(10)
        for _ in range(7):
            trace.set(scl=1, hold=10)
            trace.set(scl=0, hold=10)
        trace.set(sda=1, hold=2)
        eighth_rise = trace.tick
        trace.set(scl=1, hold=1)
        trace.set(sda=0, hold=10)
        trace.set(scl=0, hold=10)
        trace.stop(10)
        result = self.verify(trace.changes, 4)
        self.assertEqual(result["first_split"]["normalized_tick"], eighth_rise)
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual({theta: [value for _, members, kind, value in result["events"]
                                if kind == "byte" and members & (1 << (theta - 1))]
                          for theta in range(1, 5)},
                         {1: [1], 2: [1], 3: [1], 4: [0]})

    def test_invalid_inputs(self):
        for maximum in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                analyze_masked([], maximum)
        for capacity in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                analyze_masked([], 4, capacity=capacity)
        with self.assertRaises(ValueError):
            analyze_masked([(1, (1, 0)), (1, (0, 0))], 4)


if __name__ == "__main__":
    unittest.main()
