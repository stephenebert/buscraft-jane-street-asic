"""Bounded work-count comparison: indexed dispatch with a pure-transition cache.

Run: python3 experiments/transition_cache.py --output experiments/transition_cache_results.json

Each fully associative LRU entry stores the COMPLETE key (protocol state, old
filtered pins, new filtered pins) and the complete successor state/drive result.
There is no state abstraction, hashing, dropping diagnostic fields, or sharing
between different callback programs. All callbacks/states must be pure/immutable.
The cache wraps existing indexed dispatch; it does not replace its N contexts.
Every run is checked frame-for-frame against the independent deadline bank and
the existing frontier model with the SAME configured output transport latency.

Counts are logical operations, not hardware cycles, area, or measured speed.
Key equality may inspect large/variable-size states. Hits still require context
reads/writebacks and replacement bookkeeping. Cache fills are immediate in this
functional experiment. A multi-cycle callback engine would need in-flight miss
coalescing, deadline-aware result distribution, and bounded pending storage to
realize these savings. None is implemented or presumed here. Frontier callback
counts include speculation that can later be canceled. Its bookkeeping counters
and the indexed bank's context-access counts are reported separately.
The Python frontier can retain up to N regions; this is not the R=4 RTL kernel.
"""

import argparse
import hashlib
import json
from pathlib import Path
import random

from causal_frontier import frontier
from causal_population import Target, indexed, reference, target_step, write_waveform
from general_call_witness import general_call_fixture


class TransitionCache:
    """Linear equality search, MRU-first replacement; no hardware-cost shortcut."""

    def __init__(self, step, capacity):
        if type(capacity) is not int or capacity < 0:
            raise ValueError("capacity must be a nonnegative integer")
        self.step, self.capacity, self.entries = step, capacity, []
        self.stats = dict(lookups=0, key_comparisons=0, hits=0, callback_executions=0,
                          evictions=0, lru_promotions=0, peak_entries=0)
        self.misses = []

    def __call__(self, state, old, new):
        key = (state, old, new)
        self.stats["lookups"] += 1
        for index, (saved_key, answer) in enumerate(self.entries):
            self.stats["key_comparisons"] += 1
            if saved_key == key:
                self.stats["hits"] += 1
                self.misses.append(False)
                if index:
                    self.entries.insert(0, self.entries.pop(index))
                    self.stats["lru_promotions"] += 1
                return answer
        successor, drive = self.step(state, old, new)
        answer = (successor, tuple(drive))
        self.stats["callback_executions"] += 1
        self.misses.append(True)
        if self.capacity:
            if len(self.entries) == self.capacity:
                self.entries.pop()
                self.stats["evictions"] += 1
            self.entries.insert(0, (key, answer))
            self.stats["peak_entries"] = max(self.stats["peak_entries"], len(self.entries))
        return answer


def cached_indexed(levels, maximum, step, initial, output_latency, capacity):
    cache = TransitionCache(step, capacity)
    run = indexed(levels, maximum, cache, lambda _: initial,
                  output_latency=output_latency)
    offset, peak_misses = 0, 0
    for count in run["updates_per_tick"]:
        peak_misses = max(peak_misses, sum(cache.misses[offset:offset + count]))
        offset += count
    assert offset == cache.stats["lookups"] == run["stats"]["decoder_calls"]
    metrics = dict(cache.stats, capacity=capacity,
                   peak_callback_executions_per_virtual_tick=peak_misses,
                   indexed_candidate_context_visits=run["stats"]["candidate_visits"],
                   protocol_context_result_writes=cache.stats["lookups"],
                   global_age_checks=run["stats"]["age_checks"])
    return run, metrics


def count_rises(state, old, new):
    return state + int(old[0] == 0 and new[0] == 1), (0, 0)


def fixtures():
    for label, data in (("i2c_clean64", (0x0A,)), ("i2c_two_bytes64", (0xAB, 0xFF))):
        levels, _ = write_waveform(data=data, phase=80)
        yield dict(name=label, levels=tuple(levels), maximum=64, output_latency=3,
                   step=target_step, initial=Target())
    levels, _ = write_waveform(phase=20)
    for tick in range(270, 274):
        levels[tick] = (0, levels[tick][1])
    yield dict(name="i2c_glitch8", levels=tuple(levels), maximum=8, output_latency=3,
               step=target_step, initial=Target())
    general = general_call_fixture()
    for label in ("clean", "glitched"):
        yield dict(name="general_call_" + label, levels=general[label], maximum=general["maximum"],
                   output_latency=general["output_latency"], step=general["step"], initial=general["initial"])
    levels = []
    for width in range(1, 65):
        levels.extend([(0, 1)] * width + [(1, 1)] * 65)
    yield dict(name="fragmentation64", levels=tuple(levels), maximum=64, output_latency=3,
               step=count_rises, initial=0)
    # Seeded arbitrary four-state LUTs with active feedback. These are finite
    # stress cases, not a distributional claim or a claim of worst-case coverage.
    rng, pins = random.Random(650215), ((0, 0), (0, 1), (1, 0), (1, 1))
    for trial in range(12):
        table = {(state, old, new): (rng.randrange(4), rng.choice(pins))
                 for state in range(4) for old in pins for new in pins}
        def step(state, old, new, table=table):
            return table[state, old, new]
        levels = [rng.choice(pins) for _ in range(60)]
        for _ in range(24):
            levels.extend([rng.choice(pins)] * rng.randrange(1, 13))
        levels.extend([(1, 1)] * 24)
        yield dict(name="random_lut_%02d" % trial, levels=tuple(levels), maximum=8,
                   output_latency=(0, 1, 3)[trial % 3], step=step, initial=trial % 4)


def frame_digest(frames):
    digest = hashlib.sha256()
    for frame in frames:
        digest.update(repr(frame).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def study(case, capacities=(1, 2, 4, 8)):
    levels, n = case["levels"], case["maximum"]
    step, initial, latency = case["step"], case["initial"], case["output_latency"]
    bank = reference(levels, n, step, lambda _: initial, output_latency=latency)
    direct = indexed(levels, n, step, lambda _: initial, output_latency=latency)
    shared = frontier(levels, n, step, initial, output_latency=latency)
    assert bank["frames"] == direct["frames"] == shared["frames"]
    assert bank["final"] == direct["final"] == shared["final"]
    shared_stats, direct_stats = shared["stats"], direct["stats"]
    del shared, direct
    rows = []
    for capacity in capacities:
        cached, metrics = cached_indexed(levels, n, step, initial, latency, capacity)
        assert cached["frames"] == bank["frames"]
        assert cached["final"] == bank["final"]
        rows.append(metrics)
        del cached
    return dict(name=case["name"], maximum=n, output_latency=latency, input_ticks=len(levels),
                callback_state_type=type(initial).__name__,
                exact_full_frames_match=True, checked_context_snapshots=len(levels) * n,
                reference_frame_sha256=frame_digest(bank["frames"]),
                uncached_indexed=direct_stats, frontier=shared_stats, caches=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/transition-cache-results.json"))
    args = parser.parse_args()
    report = dict(scope="finite functional work counts only; no serial scheduler, silicon cost, or throughput claim",
                  policy="fully associative LRU; complete immutable state/pin keys; immediate cache fills",
                  random_lut_seed=650215,
                  source_sha256={name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                                 for name in ("transition_cache.py", "causal_population.py",
                                              "causal_frontier.py", "general_call_witness.py")},
                  limitations=["In-flight misses and result distribution are not scheduled.",
                               "Key comparisons and state copying have no assigned cycle or area cost.",
                               "The indexed bank retains all N protocol contexts.",
                               "Existing I2C states include diagnostic histories and counters.",
                               "The Python frontier can retain N regions; this is not the R=4 RTL kernel.",
                               "Each latency is verified on its own resulting closed-loop trace."],
                  fixtures=[])
    for case in fixtures():
        row = study(case)
        report["fixtures"].append(row)
        print(json.dumps({"name": row["name"], "uncached": row["uncached_indexed"]["decoder_calls"],
                          "frontier": row["frontier"]["decoder_calls"],
                          "cached": {r["capacity"]: r["callback_executions"] for r in row["caches"]}}), flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"output": str(args.output)}))


if __name__ == "__main__":
    main()
