"""Behavioral experiment for exact shared-threshold receiver monitoring.

No RTL or physical timing claims. Run with Python 3.9 or later.
"""

import argparse
import itertools
import json
import random
from dataclasses import dataclass
from typing import Tuple


# Wire order: active-low chip select, mode-0 serial clock, serial data.
IDLE = (1, 0, 0)


@dataclass(frozen=True)
class State:
    pins: Tuple[int, int, int] = IDLE
    bits: int = 0
    value: int = 0


def advance(state, pins):
    """Small demonstrator decoder; not the proposed programmable ISA."""
    if pins[0] or state.pins[0]:
        return State(pins), None
    if not state.pins[1] and pins[1]:
        value = ((state.value << 1) | pins[2]) & 255
        if state.bits == 7:
            return State(pins), value
        return State(pins, state.bits + 1, value), None
    return State(pins, state.bits, state.value), None


def transitions(changes, maximum):
    """Return raw transitions and capped dwell times, in chronological batches.

    A hardware implementation must wait maximum ticks before releasing a batch.
    Future dwell information is used only to describe this bounded lookahead.
    The final levels are assumed to persist indefinitely.
    """
    by_wire = [[] for _ in IDLE]
    previous = IDLE
    for time, levels in changes:
        for wire, value in enumerate(levels):
            if value != previous[wire]:
                by_wire[wire].append((time, value))
        previous = levels
    batches = {}
    for wire, events in enumerate(by_wire):
        for index, (time, value) in enumerate(events):
            dwell = maximum
            if index + 1 < len(events):
                dwell = min(maximum, events[index + 1][0] - time)
            batches.setdefault(time, []).append((wire, value, dwell))
    return sorted(batches.items())


def grouped(changes, maximum, capacity=None):
    """Partition thresholds only where accepted transition histories differ.

    Intervals stay disjoint and cover 1..maximum. Merge only adjacent intervals
    with identical complete decoder state. Historical output remains in receipts.
    A finite implementation returns inconclusive rather than dropping a region.
    """
    groups = [(1, maximum, State())]
    receipts = []
    peak = 1
    visits = 0
    first_split = None
    snapshots = []
    batches = transitions(changes, maximum)
    for time, events in batches:
        updated = []
        observations = []
        for low, high, state in groups:
            cuts = {low, high + 1}
            for wire, value, dwell in events:
                if value != state.pins[wire] and low <= dwell < high:
                    cuts.add(dwell + 1)
            bounds = sorted(cuts)
            for start, end in zip(bounds, bounds[1:]):
                visits += 1
                pins = list(state.pins)
                for wire, value, dwell in events:
                    if start <= dwell:
                        pins[wire] = value
                next_state, output = advance(state, tuple(pins))
                observations.append((start, end - 1, next_state.bits, next_state.value, output))
                if output is not None:
                    receipts.append((start, end - 1, time, output))
                if updated and updated[-1][1] + 1 == start and updated[-1][2] == next_state:
                    before, _, _ = updated[-1]
                    updated[-1] = (before, end - 1, next_state)
                else:
                    updated.append((start, end - 1, next_state))
        groups = updated
        peak = max(peak, len(groups))
        # Output must be compared before equal post-byte states merge. Otherwise
        # differing eighth bits could emit different bytes and immediately reset
        # both accumulators, hiding the disagreement from a state-only check.
        if first_split is None and len({(bits, value, byte) for _, _, bits, value, byte in observations}) > 1:
            first_split = {
                "normalized_tick": time,
                "reported_no_earlier_than_tick": time + maximum,
                "regions": [
                    {"thresholds": [low, high], "bits": bits, "partial_value": value, "emitted_byte": byte}
                    for low, high, bits, value, byte in observations
                ],
            }
        if capacity is not None and len(groups) > capacity:
            return {"status": "inconclusive", "overflow_tick": time, "peak_groups": peak}
        snapshots.append((time, list(groups)))
    return {
        "status": "complete",
        "groups": groups,
        "receipts": receipts,
        "peak_groups": peak,
        "state_visits": visits,
        "raw_batches": len(batches),
        "first_split": first_split,
        "snapshots": snapshots,
    }


def reference(changes, threshold, observe=()):
    """Independent concrete receiver with scheduled, cancelable filter timers.

    Filter deadlines execute before raw transitions at the same tick, so a
    pulse of width exactly threshold is accepted. Decode SPI independently of
    advance() to avoid sharing its implementation with the grouped experiment.
    """
    pending = list(IDLE)
    since = [0, 0, 0]
    filtered = list(IDLE)
    bits = 0
    value = 0
    words = []
    snapshots = {}
    observe = set(observe)
    raw = dict(changes)
    times = set(raw)
    times.update(time + threshold for time in raw)
    times.update(time + threshold for time in observe)
    for time in sorted(times):
        output = None
        old = tuple(filtered)
        for wire in range(3):
            if time - since[wire] == threshold:
                filtered[wire] = pending[wire]
        if filtered[0] or old[0]:
            bits, value = 0, 0
        elif not old[1] and filtered[1]:
            value = (value * 2 + filtered[2]) % 256
            bits += 1
            if bits == 8:
                words.append((time - threshold, value))
                output = value
                bits, value = 0, 0
        if time - threshold in observe:
            snapshots[time - threshold] = (State(tuple(filtered), bits, value), output)
        if time in raw:
            for wire in range(3):
                if pending[wire] != raw[time][wire]:
                    pending[wire] = raw[time][wire]
                    since[wire] = time
    return State(tuple(filtered), bits, value), words, snapshots


def verify_case(changes, maximum):
    result = grouped(changes, maximum)
    observations = [time for time, _ in result["snapshots"]]
    concrete = {threshold: reference(changes, threshold, observations) for threshold in range(1, maximum + 1)}
    covered = []
    for low, high, state in result["groups"]:
        for threshold in range(low, high + 1):
            covered.append(threshold)
            expected_state, expected_words, _ = concrete[threshold]
            words = [(t, b) for lo, hi, t, b in result["receipts"] if lo <= threshold <= hi]
            assert state == expected_state, (changes, threshold, state, expected_state)
            assert words == expected_words, (changes, threshold, words, expected_words)
    assert covered == list(range(1, maximum + 1))
    first_split = None
    for time, groups in result["snapshots"]:
        semantic = set()
        for low, high, state in groups:
            for threshold in range(low, high + 1):
                expected_state, output = concrete[threshold][2][time]
                assert state == expected_state, (time, threshold, state, expected_state)
                semantic.add((expected_state.bits, expected_state.value, output))
        if first_split is None and len(semantic) > 1:
            first_split = time
    reported = result["first_split"]
    assert (reported["normalized_tick"] if reported is not None else None) == first_split
    return result


def spi_trace(payload, maximum, glitch=False):
    """Slow, synthetic mode-0 transaction; optional extra clock after bit 4."""
    tick = 1
    pins = list(IDLE)
    changes = []

    def set_wire(wire, value, duration):
        nonlocal tick
        if pins[wire] != value:
            pins[wire] = value
            changes.append((tick, tuple(pins)))
        tick += duration

    hold = maximum + 2
    set_wire(0, 0, hold)
    for byte_index, byte in enumerate(payload):
        for bit in range(7, -1, -1):
            set_wire(2, (byte >> bit) & 1, hold)
            set_wire(1, 1, hold)
            set_wire(1, 0, hold)
            if glitch and byte_index == 0 and bit == 4:
                set_wire(1, 1, maximum // 2)
                set_wire(1, 0, hold)
    set_wire(0, 1, hold)
    return changes


def summarize(name, changes, maximum):
    result = verify_case(changes, maximum)
    baseline = maximum * result["raw_batches"]
    profiles = {}
    for threshold in (1, maximum // 2, maximum // 2 + 1, maximum):
        profiles[str(threshold)] = [value for _, value in reference(changes, threshold)[1]]
    return {
        "case": name,
        "threshold_count": maximum,
        "raw_transition_batches": result["raw_batches"],
        "peak_live_regions": result["peak_groups"],
        "final_live_regions": len(result["groups"]),
        "grouped_state_visits": result["state_visits"],
        "explicit_normalized_bank_state_visits": baseline,
        "state_visit_ratio": round(baseline / result["state_visits"], 3),
        "decoded_bytes_by_threshold": profiles,
        "first_semantic_split": result["first_split"],
    }


def fragmentation_trace(maximum):
    """Increasing pulse widths force many adjacent parameter regions."""
    tick = 1
    changes = [(tick, (0, 0, 0))]
    tick += maximum + 2
    for width in range(1, maximum + 1):
        changes.append((tick, (0, 1, 0)))
        tick += width
        changes.append((tick, (0, 0, 0)))
        tick += maximum + 2
    return changes


def reconverging_output_trace():
    """Different last-bit values emit different bytes into identical final states."""
    updates = {1: {0: 0}, 93: {2: 1}, 96: {2: 0}, 106: {0: 1}}
    for bit in range(8):
        updates.setdefault(10 + 12 * bit, {})[1] = 1
        updates.setdefault(16 + 12 * bit, {})[1] = 0
    pins = list(IDLE)
    changes = []
    for time, values in sorted(updates.items()):
        for wire, value in values.items():
            pins[wire] = value
        changes.append((time, tuple(pins)))
    return changes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", help="Write the reproducible report as JSON.")
    args = parser.parse_args()
    # Enumerate all three-wire raw histories of four ticks, including illegal
    # SPI waveforms, to test the reduction without protocol-validity assumptions.
    levels = list(itertools.product((0, 1), repeat=3))
    exhaustive = 0
    for sequence in itertools.product(levels, repeat=4):
        verify_case(list(enumerate(sequence, 1)), 4)
        exhaustive += 1

    rng = random.Random(1701)
    randomized = 500
    for _ in range(randomized):
        maximum = rng.choice((1, 2, 4, 8, 16, 32))
        time = 0
        changes = []
        for _ in range(rng.randint(10, 80)):
            time += rng.randint(1, maximum + 2)
            changes.append((time, tuple(rng.randrange(2) for _ in range(3))))
        verify_case(changes, maximum)

    maximum = 64
    payload = [0xA5, 0x3C]
    clean = spi_trace(payload, maximum)
    faulty = spi_trace(payload, maximum, glitch=True)
    for threshold in range(1, maximum + 1):
        assert [b for _, b in reference(clean, threshold)[1]] == payload
    assert [b for _, b in reference(faulty, maximum)[1]] == payload
    assert [b for _, b in reference(faulty, 1)[1]] != payload
    assert grouped(faulty, maximum, capacity=1)["status"] == "inconclusive"
    fragmented = fragmentation_trace(maximum)
    stress = verify_case(fragmented, maximum)
    assert stress["peak_groups"] == maximum
    overflow = grouped(fragmented, maximum, capacity=8)
    assert overflow["status"] == "inconclusive"
    reconverged = verify_case(reconverging_output_trace(), 4)
    assert reconverged["first_split"]["normalized_tick"] == 94
    assert len(reconverged["groups"]) == 1
    report = {
        "model": "Equal integer inertial threshold on all three wires; deadlines before raw edges.",
        "scope": "Behavioral simulation; no RTL, silicon area, throughput, or novelty proof.",
        "exhaustive_histories": exhaustive,
        "random_histories": randomized,
        "random_seed": 1701,
        "checks": "Final states, normalized intermediate states, byte events, and first semantic split match independently scheduled receiver models.",
        "cases": [summarize("clean_spi", clean, maximum), summarize("extra_clock_pulse", faulty, maximum)],
        "adversarial_fragmentation": {
            "threshold_count": maximum,
            "peak_live_regions": stress["peak_groups"],
            "distinct_final_states": len({state for _, _, state in stress["groups"]}),
            "eight_region_capacity_result": overflow,
            "meaning": "Adjacent-interval storage can fragment even when nonadjacent states match; compression is not guaranteed.",
        },
        "reconverging_output_check": {
            "first_split_tick": reconverged["first_split"]["normalized_tick"],
            "final_regions": len(reconverged["groups"]),
            "meaning": "Different emitted bytes remain reported after their decoder states merge.",
        },
    }
    encoded = json.dumps(report, indent=2) + "\n"
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    main()
