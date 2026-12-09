"""Independent differential and directed checks. Run with unittest discovery."""

import itertools
import random
import unittest

from i2c_agreement import State, Trace, analyze, fragmentation_trace, semantic, signature, write_trace
from i2c_reference import reference


def verify(changes, maximum):
    grouped = analyze(changes, maximum, snapshots=True)
    bank = analyze(changes, maximum, method="bank")
    assert signature(grouped) == signature(bank)
    ticks = [tick for tick, _ in grouped["snapshots"]]
    concrete = {theta: reference(changes, theta, ticks) for theta in range(1, maximum + 1)}
    for low, high, state in grouped["groups"]:
        for theta in range(low, high + 1):
            expected = concrete[theta]
            assert tuple(state) == expected["state"]
            actual = [(t, k, v) for t, m, k, v in grouped["events"] if m & (1 << (theta - 1))]
            assert actual == expected["events"], (theta, actual, expected["events"])
    first_split = None
    for tick, groups in grouped["snapshots"]:
        interpretations = set()
        coverage = []
        for low, high, state in groups:
            for theta in range(low, high + 1):
                coverage.append(theta)
                ref_state, output = concrete[theta]["snapshots"][tick]
                assert tuple(state) == ref_state, (tick, theta, state, ref_state)
                interpretations.add(semantic(State(*ref_state), output))
        assert coverage == list(range(1, maximum + 1))
        if first_split is None and len(interpretations) > 1:
            first_split = tick
    reported = grouped["first_split"]
    assert first_split == (None if reported is None else reported["normalized_tick"])
    return grouped


class AgreementTests(unittest.TestCase):
    def test_exhaustive_short_histories(self):
        levels = list(itertools.product((0, 1), repeat=2))
        for sequence in itertools.product(levels, repeat=6):
            verify(list(enumerate(sequence)), 4)

    def test_seeded_random_histories(self):
        rng = random.Random(1701)
        for _ in range(500):
            maximum = rng.choice((1, 2, 4, 8, 16, 32, 64))
            tick, changes = 0, []
            for _ in range(rng.randint(10, 70)):
                tick += rng.randint(1, maximum + 2)
                changes.append((tick, (rng.randrange(2), rng.randrange(2))))
            verify(changes, maximum)

    def test_clean_known_bytes_and_ack(self):
        changes, _ = write_trace(64, frames=1)
        result = verify(changes, 64)
        self.assertIsNone(result["first_split"])
        self.assertEqual(result["peak_groups"], 1)
        self.assertEqual([v for _, _, k, v in result["events"] if k == "byte"],
                         [0xA0] + [(i * 53) & 255 for i in range(8)])
        self.assertEqual([v for _, _, k, v in result["events"] if k == "ack"], [0] * 9)

    def test_restart_nack_and_stop(self):
        trace = Trace()
        trace.start(10)
        trace.byte(0xA0, 10)
        trace.set(sda=1, hold=10)
        trace.set(scl=1, hold=10)
        trace.start(10)
        trace.byte(0xA1, 10, ack=1)
        trace.stop(10)
        result = verify(trace.changes, 4)
        self.assertEqual([(k, v) for _, _, k, v in result["events"] if k != "byte"],
                         [("start", None), ("ack", 0), ("restart", None), ("ack", 1), ("stop", None)])

    def test_exact_threshold_and_zero_tick(self):
        result = verify([(0, (1, 0)), (2, (1, 1))], 3)
        self.assertEqual(result["events"], [(0, 3, "start", None), (2, 3, "stop", None)])
        self.assertEqual(len(result["groups"]), 1)

    def test_emitted_byte_survives_reconvergence(self):
        trace = Trace()
        trace.start(10)
        for _ in range(7):
            trace.set(scl=1, hold=10)
            trace.set(scl=0, hold=10)
        # Brief SDA pulse straddles eighth rising edge. Receivers emit 0 or 1
        # and then reset partial_value into the same state after the pulse.
        trace.set(sda=1, hold=2)
        eighth_rise = trace.tick
        trace.set(scl=1, hold=1)
        trace.set(sda=0, hold=10)
        trace.set(scl=0, hold=10)
        trace.stop(10)
        result = verify(trace.changes, 4)
        bytes_by_threshold = {
            theta: [v for _, m, k, v in result["events"] if k == "byte" and m & (1 << (theta - 1))]
            for theta in range(1, 5)
        }
        self.assertEqual(bytes_by_threshold, {1: [1], 2: [1], 3: [1], 4: [0]})
        # SDA falling while SCL high also becomes START for low thresholds;
        # the historical bytes must still be retained despite later reset.
        self.assertEqual(result["first_split"]["normalized_tick"], eighth_rise)
        self.assertEqual(len(result["groups"]), 1)

    def test_fragmentation_and_capacity(self):
        changes, _ = fragmentation_trace(64, repeats=1)
        result = verify(changes, 64)
        self.assertGreater(result["peak_groups"], 8)
        limited = analyze(changes, 64, capacity=8)
        self.assertEqual(limited["status"], "inconclusive")
        self.assertNotIn("events", limited)

    def test_selected_known_receivers(self):
        changes, _ = write_trace(8, frames=1, glitch=True)
        result = analyze(changes, 8, method="bank", thresholds=(5, 7))
        for theta in (5, 7):
            self.assertEqual([(t, k, v) for t, m, k, v in result["events"] if m & (1 << (theta - 1))],
                             reference(changes, theta)["events"])

    def test_reject_bad_inputs(self):
        for changes, maximum in [([], 0), ([(0, (2, 0))], 4), ([(0, (1, 1)), (0, (0, 0))], 4)]:
            with self.assertRaises(ValueError):
                analyze(changes, maximum)


if __name__ == "__main__":
    unittest.main()
