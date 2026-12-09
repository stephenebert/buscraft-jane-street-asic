"""Bounded search for General Call corruption with qualified singleton runs.

Only SCL low pulses are injected into a fixed controller trace. The sparse
screen uses pending deadlines and the existing pure command-aware Target
callback. Random cross-checks and every candidate hit use the independent
tick-by-tick reference. A negative result is not an impossibility proof.
"""

import argparse
import hashlib
import itertools
import json
from pathlib import Path
import platform
import random
import sys
import time

from causal_population import Target, reference, write_waveform
from general_call_witness import general_call_fixture, general_call_step, data_bytes


ROOT = Path(__file__).resolve().parents[1]
SEED = 581932
PHASES = (12, 15, 18, 21)
LATENCIES = (0, 1, 3)
THRESHOLDS = (4, 5, 6, 7, 8)
SOURCE_PATHS = (
    "experiments/search_complete_general_call.py",
    "experiments/causal_population.py",
    "experiments/general_call_witness.py",
    "experiments/causal_frontier.py",
)


def source_hashes():
    return {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
            for path in SOURCE_PATHS}


def sparse(levels, thresholds, latency, ack_ticks):
    """Selected participants with individual pending deadlines and drive state."""
    edges = [(i, p) for i, p in enumerate(levels)
             if not i or p != levels[i - 1]]
    size = len(thresholds)
    states = [Target(address=0) for _ in thresholds]
    filtered = [(1, 1)] * size
    pending = [[None, None] for _ in thresholds]
    drives = [(0, 0)] * size
    commands = [(0, 0)] * size
    queue = []
    raw = ext = (1, 1)
    ep = ap = 0
    acks = []
    end = len(levels) - 1
    while True:
        due = [p[0] for row in pending for p in row if p is not None]
        if ep < len(edges):
            due.append(edges[ep][0])
        if ap < len(ack_ticks):
            due.append(ack_ticks[ap])
        if queue:
            due.append(queue[0][0])
        if not due or min(due) > end:
            break
        tick = min(due)
        for i in range(size):
            old = filtered[i]
            new = list(old)
            for w in range(2):
                if pending[i][w] is not None and pending[i][w][0] == tick:
                    new[w] = pending[i][w][1]
                    pending[i][w] = None
            new = tuple(new)
            if new != old:
                filtered[i] = new
                states[i], cmd = general_call_step(states[i], old, new)
                if cmd != commands[i]:
                    commands[i] = cmd
                    queue.append((tick + latency, i, cmd))
        # Common nonnegative transport latency preserves insertion time order.
        while queue and queue[0][0] == tick:
            _, i, cmd = queue.pop(0)
            drives[i] = cmd
        if ep < len(edges) and edges[ep][0] == tick:
            ext = edges[ep][1]
            ep += 1
        nxt = tuple(int(ext[w] and not any(d[w] for d in drives)) for w in range(2))
        for w in range(2):
            if raw[w] != nxt[w]:
                for i, theta in enumerate(thresholds):
                    pending[i][w] = ((tick + theta, nxt[w])
                                     if filtered[i][w] != nxt[w] else None)
        raw = nxt
        if ap < len(ack_ticks) and tick == ack_ticks[ap]:
            acks.append(raw[1] == 0)
            ap += 1
    return states, tuple(acks), raw


def apply(clean, glitches):
    out = list(clean)
    for start, width in glitches:
        for tick in range(start, min(len(out), start + width)):
            out[tick] = (0, out[tick][1])
    return out


def checked(levels, thresholds, latency, acks):
    """Check complete final Target states, final bus and controller ACK samples."""
    states, observed, raw = sparse(levels, thresholds, latency, acks)
    active = set(thresholds)
    bank = reference(levels, max(active), general_call_step,
                     lambda t: Target(address=0) if t in active else None,
                     output_latency=latency)
    assert tuple(states) == tuple(bank["final"].states[t - 1] for t in thresholds)
    assert raw == bank["final"].raw
    assert observed == tuple(bank["frames"][t].raw[1] == 0 for t in acks)
    return bank


def singleton_ok(run):
    states, acks, raw = run
    s = states[0]
    return (data_bytes(s) == (6,) and acks == (True, True)
            and s.phase == "idle" and s.stops == 1 and raw == (1, 1)
            and s.ack_assertions == s.ack_releases == 2)


def positive_control():
    """The known pair corrupts a byte, but its theta7 singleton must fail."""
    fixture = general_call_fixture()
    results = {}
    for group in ((5,), (7,), (5, 7)):
        levels, latency, acks = (fixture["glitched"], fixture["output_latency"],
                                 fixture["ack_ticks"])
        checked(levels, group, latency, acks)
        results[group] = sparse(levels, group, latency, acks)
    assert data_bytes(results[(5,)][0][0]) == (6,)
    assert data_bytes(results[(7,)][0][0]) == (6,)
    assert [data_bytes(s) for s in results[(5, 7)][0]] == [(6,), (4,)]
    assert results[(5,)][1] == (True, True)
    assert results[(7,)][1] == (True, False)
    assert results[(5, 7)][1] == (True, True)
    assert singleton_ok(results[(5,)]) and not singleton_ok(results[(7,)])
    return dict(passed=True, independent_reference_verified=True,
                glitches=fixture["glitches"], output_latency=fixture["output_latency"],
                ack_ticks=fixture["ack_ticks"], singleton5_data=(6,),
                singleton7_data=(6,), joint_data=((6,), (4,)),
                singleton5_acks=results[(5,)][1], singleton7_acks=results[(7,)][1],
                joint_acks=results[(5, 7)][1], singleton7_qualified=False)


def study(trials):
    rng = random.Random(SEED)
    count = qualified = groups = 0
    begin = time.monotonic()
    hashes = source_hashes()
    control = positive_control()
    # These draws intentionally precede the search, preserving the scratch seed.
    for _ in range(48):
        phase = rng.choice(PHASES)
        clean, acks = write_waveform(address=0, data=(6,), phase=phase)
        gs = [(rng.randrange(phase, len(clean) - phase), rng.randrange(1, 9))
              for _ in range(3)]
        levels = apply(clean, gs)
        checked(levels, tuple(sorted(rng.sample(range(3, 9), 3))),
                rng.choice(LATENCIES), acks)
    print("Positive control and 48 independent-reference checks passed.", flush=True)
    config = [(p, lat) for p in PHASES for lat in LATENCIES]
    tested = set()
    hit = None
    for trial in range(trials):
        phase, latency = config[trial % len(config)]
        clean, acks = write_waveform(address=0, data=(6,), phase=phase)
        high_starts = [i for i in range(1, len(clean))
                       if clean[i][0] and not clean[i - 1][0]]
        targeted = [x for x in high_starts if 24 * phase <= x <= 33 * phase
                    or 44 * phase <= x <= 56 * phase]
        starts = targeted if trial % 4 else high_starts
        gs = []
        for _ in range(rng.choice((1, 2, 2, 3))):
            anchor = rng.choice(starts)
            offset = rng.choice((-2, -1, 0, 1, 2, 3, 4,
                                 phase // 2, phase - 5, phase - 3, phase - 1))
            gs.append((anchor + offset, rng.randrange(1, 9)))
        gs = tuple(sorted(gs))
        key = phase, latency, gs
        if key in tested:
            continue
        tested.add(key)
        levels = apply(clean, gs)
        count += 1
        good = [theta for theta in THRESHOLDS
                if singleton_ok(sparse(levels, (theta,), latency, acks))]
        if len(good) < 2:
            continue
        qualified += 1
        for group in itertools.chain(itertools.combinations(good, 2),
                                     itertools.combinations(good, 3)):
            if max(group) > 1.6 * min(group):
                continue
            groups += 1
            run = sparse(levels, group, latency, acks)
            if any(data_bytes(s) == (4,) for s in run[0]):
                for theta in group:
                    checked(levels, (theta,), latency, acks)
                checked(levels, group, latency, acks)
                hit = dict(phase=phase, output_latency=latency, thresholds=group,
                           glitches=gs, ack_ticks=acks, joint_acks=run[1],
                           joint_raw=run[2], joint_states=[vars(s) for s in run[0]],
                           independent_reference_verified=True)
                break
        if hit is not None:
            break
        if trial % 1000 == 0:
            print(dict(trial=trial, descriptions=count, eligible=qualified,
                       groups=groups, seconds=round(time.monotonic()-begin, 2)), flush=True)
    if source_hashes() != hashes:
        raise RuntimeError("Source files changed during the study")
    return dict(hit=hit is not None, witness=hit, unique_descriptions=count,
                descriptions_with_two_qualified_singletons=qualified,
                eligible_groups_simulated=groups, seconds=time.monotonic()-begin,
                seed=SEED, random_trials_requested=trials,
                random_trials_completed=trial + 1, phases=PHASES,
                output_latencies=LATENCIES, thresholds=THRESHOLDS,
                maximum_threshold_ratio=1.6, pulse_width_range=(1, 8),
                pulse_count_choices=(1, 2, 2, 3), group_sizes=(2, 3),
                positive_control=control, independent_random_checks=48,
                reference_check_scope="Complete final Target states, final raw pins, "
                                      "and both controller ACK samples; not every frame.",
                interpretation="Sampled SCL-low pulse descriptions only. Different "
                               "descriptions may yield identical waveforms or no-op pulses. "
                               "A negative result is not an impossibility proof.",
                python_version=platform.python_version(), source_sha256=hashes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=12000,
                        help="number of seeded random descriptions to draw (default: 12000)")
    parser.add_argument("--output", type=Path,
                        default=ROOT / "build" / "complete_general_call_search_results.json",
                        help="JSON report path (default: repository build directory)")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be positive")
    if sys.flags.optimize:
        parser.error("run without -O so verification assertions remain enabled")
    result = study(args.trials)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    main()
