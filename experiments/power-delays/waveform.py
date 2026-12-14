# SPDX-License-Identifier: Apache-2.0
"""Compare the flattened design nets once each. Ignore simulator-internal nodes."""

from collections import Counter, defaultdict
import csv
from hashlib import sha256
from statistics import median

from ..build7.blind.run import require
from ..build7.power.activity import WINDOW_PS

PERIOD = 20_000
SHIFT = 5_000
CYCLES = WINDOW_PS // PERIOD


def cycles(path, origin, shift=SHIFT):
    """Icarus VCD, restricted to the direct pins_tb/dut scope."""
    with path.open("rb") as f:
        header = f.read().split(b"$enddefinitions $end\n", 1)[0]
        require(b"$timescale\n\t1ps\n" in header, "time base")
        f.seek(len(header) + len(b"$enddefinitions $end\n"))
        scope = b"$scope module pins_tb $end\n$scope module dut $end\n"
        declarations = header.split(scope, 1)[1].split(b"$scope ", 1)[0]
        defs = {}
        for line in declarations.splitlines():
            _, kind, width, key, name, *rest = line.split()
            require(
                kind == b"wire" and key not in defs and width in (b"1", b"8"), "wire definition"
            )
            defs[key] = name
        require(len(defs) == len(set(defs.values())) == 31692, "wire inventory")
        yield declarations, defs
        initial = {}
        events = []
        cycle = -1
        t = None
        for line in f:
            if line.startswith(b"#"):
                stamp = int(line[1:])
                if t is None:
                    require(stamp == origin, "capture origin")
                t = stamp - origin - shift
                if t <= -shift:
                    continue
                while t >= (cycle + 1) * PERIOD:
                    yield initial if cycle < 0 else events
                    events = []
                    cycle += 1
                    if cycle == CYCLES:
                        return
            elif not line.startswith(b"$"):
                if line.startswith(b"b"):
                    value, key = line[1:].split()
                    value = value.rjust(8, value[:1] if value[:1] in (b"x", b"z") else b"0")
                else:
                    key, value = line[1:-1], line[:1]
                if key in defs:
                    if cycle < 0:
                        initial[key] = value
                    else:
                        events.append((t, key, value))
        raise ValueError("short VCD")


def change(key, value):
    return (value + key if len(value) == 1 else b"b" + value + b" " + key) + b"\n"


def paths(state, events, totals):
    bits = defaultdict(list)
    for t, key, value in events:
        previous = state[key]
        state[key] = value
        if len(value) == 1:
            edges = [(key, previous, value)]
        else:
            edges = [
                (key + b"[%d]" % (7 - i), bytes([a]), bytes([b]))
                for i, (a, b) in enumerate(zip(previous, value))
                if a != b
            ]
        for bit, a, b in edges:
            if a != b:
                bits[bit].append((t, a, b))
                totals["binary" if a + b in (b"01", b"10") else "unknown"] += 1
    return bits


def compare(root, origin):
    waves = [
        cycles(root / name / "raw.vcd", origin)
        for name in ("matched", "timed", "functional", "adapted")
    ]
    header, defs = next(waves[0])
    require(all(next(w)[0] == header for w in waves[1:]), "declarations")
    states = [next(w) for w in waves]
    require(all(st == states[0] for st in states) and set(states[0]) == set(defs), "initial state")
    clocks = {k for k, name in defs.items() if name.startswith((b"clk", b"delaynet_"))}
    require(len(clocks) == 571 and defs[b"!"] == b"clk", "clock nets")
    totals = [Counter(), Counter()]
    rows = []
    affected = set()
    widths = []
    pulses = Counter()
    examples = []
    guard = PERIOD
    original = Counter()
    mismatches = 0
    for i, (a, b, c, d) in enumerate(zip(*waves, strict=True)):
        guard = min(
            guard,
            a[0][0] % PERIOD,
            b[0][0] % PERIOD,
            PERIOD - a[-1][0] % PERIOD,
            PERIOD - b[-1][0] % PERIOD,
        )
        func_counts, timed_counts = Counter(), Counter()
        plain = paths(states[0], a, func_counts)
        baseline = paths(states[2], c, original)
        require(baseline == paths(states[3], d, Counter()), "adapted zero-delay control")
        if states[0] != states[2]:
            mismatches += sum(v != states[2][k] for k, v in states[0].items())
        timed = paths(states[1], b, timed_counts)
        totals[0].update(func_counts)
        totals[1].update(timed_counts)
        require(states[0] == states[1], f"end of cycle {i}")
        for changes in (plain, timed):
            require(
                changes[b"!"]
                == [(i * PERIOD + 5000, b"0", b"1"), (i * PERIOD + 15000, b"1", b"0")],
                "clock phase",
            )
            require(
                all(
                    len(changes[k]) == 2
                    and changes[k][0][1:] == (b"0", b"1")
                    and changes[k][1][1:] == (b"1", b"0")
                    for k in clocks
                ),
                "clock endpoints",
            )
        require(all(k in clocks or len(v) == 1 for k, v in plain.items()), "functional activity")
        known_extra, stable = 0, 0
        for key, events in timed.items():
            if key in clocks or len(events) < 2:
                continue
            if any(x + y not in (b"01", b"10") for _, x, y in events):
                pulses["mixed_bit_cycles"] += 1
                continue
            require(key in defs and len(states[1][key]) == 1, "unexpected multi-edge vector")
            extra = len(events) - len(plain.get(key, ()))
            require(extra % 2 == 0, "edge parity")
            known_extra += extra
            affected.add(key)
            pulses["extra_edges"] += extra
            pulses["known_bit_cycles"] += 1
            if len(events) == 2:
                stable += 1
                widths.append(events[1][0] - events[0][0])
                if len(examples) < 3:
                    examples.append(
                        dict(
                            net=defs[key].decode(),
                            start_ps=events[0][0],
                            stop_ps=events[1][0],
                            pulse=int(events[0][2]),
                        )
                    )
        rows.append(
            (
                i,
                func_counts["binary"],
                func_counts["unknown"],
                timed_counts["binary"],
                timed_counts["unknown"],
                known_extra,
                stable,
            )
        )
    require(i + 1 == CYCLES and guard > 0, "clipped sample")
    with (root / "cycles.csv").open("w", newline="") as f:
        table = csv.writer(f, lineterminator="\n")
        table.writerow(
            [
                "cycle",
                "matched_binary",
                "matched_xz",
                "sdf_binary",
                "sdf_xz",
                "extra_binary_edges_in_known_bit_cycles",
                "two_edge_pulses",
            ]
        )
        table.writerows(rows)
    widths.sort()
    pulses["affected_nets"] = len(affected)
    require(widths[0] > 0, "zero-time pulse")
    return dict(
        clock_transitions=2 * len(clocks) * CYCLES,
        sampled_bits=sum(map(len, states[0].values())),
        original=dict(original),
        original_boundary_wire_differences=mismatches,
        matched=dict(totals[0]),
        timed=dict(totals[1]),
        pulse_counts=dict(pulses),
        two_edge_widths_ps=dict(
            count=len(widths),
            minimum=min(widths),
            median=round(median(widths)),
            maximum=max(widths),
        ),
        examples=examples,
        guard_ps=guard,
        cycles_sha256=sha256((root / "cycles.csv").read_bytes()).hexdigest(),
    )


def vcd_digest(path):
    data = path.read_bytes()
    return sha256(data[data.index(b"$version") :]).hexdigest()


def recheck(root, counts):
    """Read back the exact full VCDs supplied to OpenSTA, including the control."""
    waves = [
        cycles(root / name / "activity.vcd", 0, 0) for name in ("matched", "timed", "filtered")
    ]
    header = next(waves[0])
    require(all(next(w) == header for w in waves[1:]), "filtered declarations")
    states = [next(w) for w in waves]
    require(states[0] == states[1] == states[2], "filtered initial")
    sums = [Counter(), Counter(), Counter()]
    for i, row in enumerate(zip(*waves, strict=True)):
        for state, events, total in zip(states, row, sums):
            paths(state, events, total)
        require(states[0] == states[1] == states[2], f"filtered endpoints {i}")
    expected = counts["timed"]["binary"] - counts["pulse_counts"]["extra_edges"]
    require(i + 1 == CYCLES and sums[:2] == [counts["matched"], counts["timed"]], "emitted totals")
    require(sums[2] == dict(binary=expected, unknown=counts["timed"]["unknown"]), "filtered edges")
    return dict(filtered=sums[2])
