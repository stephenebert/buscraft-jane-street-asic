"""Reproduce causal sharing counts and a counterexample to endpoint sampling.

These are algorithm operation counts, not CPU or RTL speed measurements.
The same-address target experiment is synthetic, not a normal board topology.
"""

import argparse
import hashlib
import json
from pathlib import Path

from causal_frontier import frontier
from causal_population import Target, indexed, reference, target_step, write_waveform


def selected_bank(levels, maximum, selected, latency, address=0x50):
    """Disabled contexts never drive; their filter activity cannot affect the bus."""
    def step(state, old, new):
        enabled, target = state
        if not enabled:
            return state, (0, 0)
        target, drive = target_step(target, old, new)
        return (enabled, target), drive
    return reference(levels, maximum, step,
                     lambda theta: (theta in selected, Target(address=address)),
                     output_latency=latency)


def interior_witness(maximum=64, latency=0):
    levels, _ = write_waveform(data=(0x55,), phase=80)
    glitches = ((2963, 2965), (3443, 3448))
    for start, end in glitches:
        for tick in range(start, end):
            levels[tick] = (0, levels[tick][1])
    endpoints = selected_bank(levels, maximum, {1, maximum}, latency)
    triple = selected_bank(levels, maximum, {1, 3, maximum}, latency)
    explicit = indexed(levels, maximum, target_step, lambda _: Target(),
                       output_latency=latency)
    shared = frontier(levels, maximum, target_step, Target(), output_latency=latency)
    assert shared["frames"] == explicit["frames"]
    rows = []
    for name, run, wrapped in (("endpoints", endpoints, True),
                               ("plus_interior_3", triple, True),
                               ("full_population", shared, False)):
        differences = [a.tick for a, b in zip(run["frames"], endpoints["frames"])
                       if a.raw != b.raw]
        first = run["frames"][differences[0]] if differences else None
        last_state = run["final"].states[-1]
        if wrapped:
            last_state = last_state[1]
        rows.append(dict(name=name, first_difference=first.tick if first else None,
                         different_ticks=len(differences),
                         raw_at_first_difference=first.raw if first else None,
                         sda_low_drivers_at_first_difference=(
                             [i + 1 for i, drive in enumerate(first.drives) if drive[1]]
                             if first else []),
                         slowest_received=last_state.received))
    assert rows[1]["first_difference"] is not None
    return dict(maximum=maximum, output_latency=latency, glitches=glitches,
                cases=rows, frontier_stats=shared["stats"])


def measure():
    rows = []
    for data in ((0x0A,), (0xAB, 0xFF)):
        levels, _ = write_waveform(data=data, phase=80)
        for maximum in (1, 8, 32, 64):
            shared = frontier(levels, maximum, target_step, Target(),
                              output_latency=3, capture=False)
            explicit = indexed(levels, maximum, target_step, lambda _: Target(),
                               output_latency=3, capture=False)
            assert shared["final"] == explicit["final"]
            rows.append(dict(payload=list(data), maximum=maximum,
                             output_latency=3, frontier=shared["stats"],
                             indexed=explicit["stats"]))
    def count(state, old, new):
        return state + int(old[0] == 0 and new[0] == 1), (0, 0)
    n, adversarial = 64, []
    for width in range(1, n + 1):
        adversarial.extend([(0, 1)] * width + [(1, 1)] * (n + 1))
    fragmented = frontier(adversarial, n, count, 0, capture=False)
    explicit = indexed(adversarial, n, count, lambda _: 0, output_latency=0,
                       capture=False)
    assert fragmented["final"] == explicit["final"]
    assert fragmented["stats"]["final_regions"] == n
    folder = Path(__file__).parent
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
              for name in ("causal_population.py", "causal_frontier.py",
                           "test_causal_frontier.py", "measure_frontier.py")}
    return dict(scope="Discrete model operation counts, not runtime or hardware measurements",
                source_sha256=hashes, clean_i2c=rows,
                interior_witnesses=[interior_witness(latency=latency) for latency in (0, 3)],
                adversarial=dict(maximum=n, frontier=fragmented["stats"],
                                 indexed=explicit["stats"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.dumps(measure(), indent=2) + "\n"
    if args.output:
        args.output.write_text(result)
        print("Wrote", args.output)
    else:
        print(result, end="")
