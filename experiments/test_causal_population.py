"""Behavior falsifiers, not area or hardware latency measurements."""

import itertools
import random
import unittest

from causal_population import Target, indexed, reference, target_step, write_waveform


def active_step(state, old, new):
    """Synthetic cross-coupled feedback, deliberately not a protocol claim."""
    count, theta = state
    count += 1
    return (count, theta), (
        int(new[1] == 0 and (count + theta) % 3 == 0),
        int(new[0] == 0 and (count + theta) % 2 == 0))


class CausalPopulationTests(unittest.TestCase):
    def compare(self, levels, maximum, step=active_step, initial=None, latency=1):
        if initial is None:
            initial = lambda theta: (0, theta)
        args = (levels, maximum, step, initial, latency)
        bank, shared = reference(*args), indexed(*args)
        self.assertEqual(bank["frames"], shared["frames"])
        self.assertEqual(bank["final"], shared["final"])
        self.assertEqual(bank["updates_per_tick"], shared["updates_per_tick"])
        self.assertLessEqual(max(shared["updates_per_tick"]), 2)
        self.assertLessEqual(shared["stats"]["peak_context_visits"], 2)
        self.assertEqual(bank["stats"]["command_commits"], shared["stats"]["command_commits"])
        return shared

    def test_exhaustive_short_external_histories(self):
        for history in itertools.product(((0, 0), (0, 1), (1, 0), (1, 1)), repeat=5):
            for latency in (0, 1, 3):
                self.compare(history + ((1, 1),) * 8, 3, latency=latency)

    def test_random_64_with_feedback(self):
        rng = random.Random(41907)
        commits = 0
        for _ in range(100):
            levels = []
            for _ in range(15):
                levels.extend([(rng.randrange(2), rng.randrange(2))] * rng.randrange(1, 90))
            levels.extend([(1, 1)] * 70)
            result = self.compare(levels, 64, latency=rng.randrange(5))
            commits += result["stats"]["command_commits"]
        self.assertGreater(commits, 100)

    def test_tied_pins_are_one_atomic_callback(self):
        def record(state, old, new):
            return state + ((old, new),), (0, 0)
        run = self.compare([(0, 0)] * 5, 3, record, lambda _: ())
        self.assertEqual(run["final"].states, ((((1, 1), (0, 0)),),) * 3)
        self.assertEqual(run["stats"]["decoder_calls"], 3)

    def test_exact_width_expires_before_raw_return(self):
        def record(state, old, new):
            return state + ((old, new),), (0, 0)
        run = self.compare([(0, 1)] * 2 + [(1, 1)] * 5, 3, record, lambda _: ())
        self.assertEqual(run["frames"][2].filtered, ((0, 1), (0, 1), (1, 1)))
        self.assertEqual(tuple(map(len, run["final"].states)), (2, 2, 0))

    def test_output_latency_and_feedback_are_visible(self):
        def mirror(state, old, new):
            return state + 1, (0, int(new[0] == 0))
        levels = [(0, 1)] * 5 + [(1, 1)] * 8
        run = self.compare(levels, 2, mirror, lambda _: 0, latency=2)
        self.assertEqual(run["frames"][1].commands[0], (0, 1))
        self.assertEqual(run["frames"][2].raw, (0, 1))
        self.assertEqual(run["frames"][3].raw, (0, 0))
        self.assertEqual(run["frames"][4].filtered[0], (0, 0))
        self.assertEqual(run["frames"][8].raw, (1, 0))
        self.assertEqual(run["frames"][9].raw, (1, 1))

    def test_pending_drive_commands_keep_their_order(self):
        def mirror(state, old, new):
            return state + 1, (0, int(new[0] == 0))
        run = self.compare([(0, 1)] * 2 + [(1, 1)] * 10, 1,
                           mirror, lambda _: 0, latency=4)
        self.assertEqual(run["frames"][3].commands[0], (0, 0))
        self.assertEqual(run["frames"][4].drives[0], (0, 0))
        self.assertEqual(run["frames"][5].drives[0], (0, 1))
        self.assertEqual(run["frames"][7].drives[0], (0, 0))

    def test_actual_i2c_targets_ack_the_write(self):
        levels, ack_ticks = write_waveform(phase=80)
        run = self.compare(levels, 64, target_step, lambda _: Target(), latency=2)
        for tick in ack_ticks:
            self.assertEqual(levels[tick], (1, 1))
            self.assertEqual(run["frames"][tick].raw, (1, 0))
        for state in run["final"].states:
            self.assertEqual(state.received, (("address", 0xA0), ("data", 0x0A)))
            self.assertEqual((state.starts, state.stops), (1, 1))
            self.assertEqual((state.ack_assertions, state.ack_releases), (2, 2))
        self.assertEqual(run["final"].raw, (1, 1))

    def test_wrong_address_never_acknowledges(self):
        levels, ack_ticks = write_waveform(address=0x51, phase=10)
        run = self.compare(levels, 4, target_step, lambda _: Target())
        for tick in ack_ticks:
            self.assertEqual(run["frames"][tick].raw, (1, 1))
        self.assertTrue(all(s.ack_assertions == 0 for s in run["final"].states))

    def test_i2c_filter_mismatch_changes_data_and_ack_timing(self):
        levels, _ = write_waveform(phase=20)
        # Four-tick low pulse inside the fourth address-bit high phase.
        # Target behavior never reads this injection configuration.
        for tick in range(270, 274):
            levels[tick] = (0, levels[tick][1])
        run = self.compare(levels, 8, target_step, lambda _: Target())
        for theta, state in enumerate(run["final"].states, 1):
            expected = 0x05 if theta <= 4 else 0x0A
            self.assertEqual(state.received, (("address", 0xA0), ("data", expected)))
            self.assertEqual((state.ack_assertions, state.ack_releases), (2, 2))
        self.assertTrue(any(f.commands[0] != f.commands[7] for f in run["frames"]))
        self.assertEqual(run["final"].raw, (1, 1))

    def test_capture_disabled_and_operation_scaling(self):
        levels = [(1, 1)] * 5 + [(0, 1)] * 80
        for maximum in (1, 8, 32, 64):
            args = (levels, maximum, active_step, lambda theta: (0, theta))
            bank = reference(*args, capture=False)
            shared = indexed(*args, capture=False)
            self.assertEqual(shared["frames"], ())
            self.assertEqual(bank["final"], shared["final"])
            self.assertEqual(shared["stats"]["age_checks"], 2 * len(levels))
            self.assertEqual(bank["stats"]["filter_checks"], 2 * maximum * len(levels))
            self.assertLessEqual(shared["stats"]["candidate_visits"], 2 * len(levels))

    def test_invalid_inputs(self):
        for run in (reference, indexed):
            for maximum in (0, -1, 1.5, True):
                with self.assertRaises(ValueError):
                    run([(1, 1)], maximum, active_step)
            for latency in (-1, 1.5, True):
                with self.assertRaises(ValueError):
                    run([(1, 1)], 1, active_step, output_latency=latency)
            for levels in ([], [(1,)], [(1, 2)], [(1.0, 0)]):
                with self.assertRaises(ValueError):
                    run(levels, 1, active_step)


if __name__ == "__main__":
    unittest.main()
