"""Cache semantics and closed-loop equivalence, independent of frontier internals."""

import itertools
import unittest

from causal_population import reference
from general_call_witness import general_call_fixture
from transition_cache import TransitionCache, cached_indexed


class TransitionCacheTests(unittest.TestCase):
    def test_full_state_and_both_pin_vectors_are_keys(self):
        def step(state, old, new):
            return state + (old, new), new
        cache = TransitionCache(step, 8)
        calls = [((), (1, 1), (0, 1)), ((), (1, 0), (0, 1)),
                 ((), (1, 1), (1, 0)), (((9, 9),), (1, 1), (0, 1))]
        for args in calls:
            self.assertEqual(cache(*args), step(*args))
        for args in calls:
            self.assertEqual(cache(*args), step(*args))
        self.assertEqual(cache.stats["callback_executions"], 4)
        self.assertEqual(cache.stats["hits"], 4)

    def test_lru_replacement_and_zero_capacity(self):
        def step(state, old, new):
            return state + 1, (0, 0)
        cache = TransitionCache(step, 2)
        for state in (0, 1, 0, 2, 0, 1):
            cache(state, (1, 1), (0, 0))
        self.assertEqual(cache.stats["hits"], 2)
        self.assertEqual(cache.stats["callback_executions"], 4)
        self.assertEqual(cache.stats["evictions"], 2)
        uncached = TransitionCache(step, 0)
        for _ in range(3):
            uncached(0, (1, 1), (0, 0))
        self.assertEqual(uncached.stats["callback_executions"], 3)
        self.assertEqual(uncached.entries, [])

    def test_exhaustive_short_active_histories(self):
        def step(state, old, new):
            state = (state + 1) % 4
            return state, (int(state == 3 and new[1] == 0), int(state == 2 and new[0] == 0))
        for history in itertools.product(((0, 0), (0, 1), (1, 0), (1, 1)), repeat=4):
            levels = history + ((1, 1),) * 10
            for latency in (0, 1, 3):
                expected = reference(levels, 4, step, lambda _: 0, output_latency=latency)
                for capacity in (1, 2, 4, 8):
                    actual, stats = cached_indexed(levels, 4, step, 0, latency, capacity)
                    self.assertEqual(actual["frames"], expected["frames"])
                    self.assertEqual(actual["final"], expected["final"])
                    self.assertEqual(stats["lookups"], stats["hits"] + stats["callback_executions"])

    def test_general_call_preserves_all_full_state_and_output_frames(self):
        case = general_call_fixture()
        for name in ("clean", "glitched"):
            expected = reference(case[name], 8, case["step"], lambda _: case["initial"], output_latency=3)
            for capacity in (1, 2, 4, 8):
                actual, _ = cached_indexed(case[name], 8, case["step"], case["initial"], 3, capacity)
                self.assertEqual(actual["frames"], expected["frames"])
                self.assertEqual(actual["final"], expected["final"])


if __name__ == "__main__":
    unittest.main()
