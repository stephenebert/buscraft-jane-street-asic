#!/usr/bin/env python3
"""Read raw host and gate traces. No stimulus generator, design files or gold vectors needed.

Run with python3 decode.py TRIAL_DIR > result.json
Exit 0 for all three returns meeting the sample and timing checks, 1 for a
failed check, 2 for invalid or incomplete input. Frame/pulse numbers start at 1.
"""
import argparse
from bisect import bisect_left, bisect_right
import json
from pathlib import Path
import sys

LANES = "ABCD"
FRAMES, WIDTH, PULSES = 64, 24, 25
TO_CHIP = 10_000
FROM_CHIP = (10_000, 20_000, 22_000)
PROBE = 100_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def byte(s):
    """Allow X/Z in port dumps rather than treating a floating output as 0."""
    s = s.lower()
    if s.startswith("0x"):
        s = s[2:]
    require(1 <= len(s) <= 2, f"expected a hex byte, got {s!r}")
    return "".join("xxxx" if c in "xz" else f"{int(c, 16):04b}" for c in s.zfill(2))[::-1]


def read(path, host):
    rows = []
    with path.open() as stream:
        count = int(stream.readline()) if host else None
        n = 0
        for line in stream:
            if not line.strip():
                continue
            t, x, y = line.split()
            t = int(t)
            n += 1
            require(t >= 0 and (not rows or t >= rows[-1][0]), f"{path.name}: bad time {t}")
            if host:
                x, y = int(x, 16), int(y, 16)
                require(0 <= x < 256 and 0 <= y < 256, f"invalid host byte at {t}")
            else:
                x, y = byte(x), byte(y)
            # Only the final state at a given picosecond can be sampled.
            if rows and rows[-1][0] == t:
                rows.pop()
            rows.append((t, x, y))
    if host:
        require(count == n, f"input.txt declares {count} rows but contains {n}")
    else:
        require(rows and rows[0][0] == 0, "missing initial port row at t=0")
    return rows, {"rows": n, "same_ps_duplicates": n - len(rows)}


def parse_host(rows, lane):
    """Find whole pulses from clock transitions, independent of all other lanes."""
    clk = 1 << (2 * lane)
    dout = clk << 1
    prev, mask = 0, 255
    pulses = []
    rise = None
    for t, value, drive in rows:
        require(drive & clk, f"{LANES[lane]}: host clock undriven at {t}")
        if (value ^ prev) & clk:
            if value & clk:
                rise = t
            else:
                require(rise is not None, f"fall without rise at {t}")
                pulses.append((rise, t, int(bool(prev & dout))))
                rise = None
        if rise is not None and len(pulses) < FRAMES * PULSES:
            require(drive & dout, f"{LANES[lane]}: source DOUT undriven at {t}")
        if len(pulses) >= FRAMES * PULSES and (rise is not None or len(pulses) > FRAMES * PULSES):
            require(not (drive & dout), f"{LANES[lane]}: host drives replay DOUT at {t}")
            if len(pulses) == FRAMES * PULSES:
                require(not (mask & dout), f"{LANES[lane]}: DOUT still driven before first replay rise")
        prev, mask = value, drive
    require(rise is None and len(pulses) == 2 * FRAMES * PULSES,
            f"{LANES[lane]}: expected {2 * FRAMES * PULSES} complete pulses, got {len(pulses)}")
    words, replay = [], []
    for i in range(FRAMES):
        start = i * PULSES
        source = "".join(str(b) for _, _, b in pulses[start:start + PULSES])
        require(source[-1] == "1", f"{LANES[lane]}: source frame {i + 1} missing busy high")
        words.append(source[:-1])
        start += FRAMES * PULSES
        replay.append([(a, b) for a, b, _ in pulses[start:start + PULSES]])
    return words, replay


def port_history(rows, bit):
    times, levels = [], []
    for t, oe, data in rows:
        level = {"0": "z", "x": "x", "1": data[bit]}[oe[bit]]
        if not levels or levels[-1] != level:
            times.append(t)
            levels.append(level)
    return times, levels


def word(bits):
    return "0x%06x" % int(bits, 2) if set(bits) <= {"0", "1"} else "0b" + bits


def check(words, replay, history, delay):
    times, levels = history

    def sample(t):
        idx = bisect_right(times, t - delay) - 1
        return levels[idx] if idx >= 0 else "x"

    probes = {p: {"wrong_bits": 0, "wrong_words": 0, "wrong_busy": 0,
                  "unknown_or_z": 0, "failures": []} for p in ("at_100ns", "pre_fall")}
    timing = {"expected_transitions": 0, "observed_transitions": 0,
              "late_transitions": 0, "anomalies": [], "worst": None}
    ready = []
    for frame, (bits, pulses) in enumerate(zip(words, replay), 1):
        initial = sample(pulses[0][0] - 1)
        if initial != "0":
            ready.append({"frame": frame, "observed": initial})
        actual = {p: "" for p in probes}
        previous = "0"
        for pulse, ((rise, fall), target) in enumerate(zip(pulses, bits + "1"), 1):
            actual["at_100ns"] += sample(rise + PROBE)
            actual["pre_fall"] += sample(fall - 1)
            # Compare the edge sequence during the high phase *at the chip*
            # with the one transition required for a change of logical value.
            start = bisect_left(times, rise + TO_CHIP)
            end = bisect_left(times, fall + TO_CHIP)
            changed = previous != target
            timing["expected_transitions"] += int(changed)
            timing["observed_transitions"] += end - start
            before = levels[start - 1] if start else "x"
            seen = "".join(levels[start:end])
            if before != previous or seen != (target if changed else "") or fall - rise <= PROBE:
                timing["anomalies"].append({"frame": frame, "pulse": pulse, "before": before,
                    "expected_before": previous, "expected_after": target, "changes": seen,
                    "high_ps": fall - rise})
            for edge in range(start, end):
                elapsed = times[edge] + delay - rise
                timing["late_transitions"] += int(elapsed > PROBE)
                if timing["worst"] is None or elapsed > timing["worst"]["reader_ps"]:
                    timing["worst"] = {"reader_ps": elapsed, "chip_ps": elapsed - TO_CHIP - delay,
                        "frame": frame, "pulse": pulse, "rise_ps": rise, "port_edge_ps": times[edge],
                        "from": levels[edge - 1] if edge else "x", "to": levels[edge]}
            previous = target
        for p, seen in actual.items():
            wrong = [j for j, (a, b) in enumerate(zip(bits, seen), 1) if a != b]
            probes[p]["wrong_words"] += int(bool(wrong))
            probes[p]["wrong_bits"] += len(wrong)
            probes[p]["wrong_busy"] += int(seen[-1] != "1")
            probes[p]["unknown_or_z"] += seen.count("x") + seen.count("z")
            if wrong or seen[-1] != "1":
                probes[p]["failures"].append({"frame": frame, "expected": word(bits),
                    "seen": word(seen[:WIDTH]), "wrong_pulses": wrong, "busy": seen[-1]})
    samples_pass = not ready and all(not v["failures"] for v in probes.values())
    timing_pass = not timing["anomalies"] and not timing["late_transitions"]
    return {"samples_pass": samples_pass, "timing_pass": timing_pass, "wrong_ready": len(ready),
            "ready_failures": ready, **probes, "timing": timing}


def analyze(folder):
    host, input_stats = read(folder / "input.txt", True)
    ports, edge_stats = read(folder / "edges.txt", False)
    streams = {name: (*parse_host(host, i), port_history(ports, i * 2 + 1))
               for i, name in enumerate(LANES)}
    cases = {}
    for delay in FROM_CHIP:
        lanes = {name: check(*stream, delay) for name, stream in streams.items()}
        worst = max((dict(lane=name, **v["timing"]["worst"]) for name, v in lanes.items()
                     if v["timing"]["worst"]), key=lambda x: x["reader_ps"], default=None)
        cases[str(delay)] = {"samples_pass": all(v["samples_pass"] for v in lanes.values()),
                             "timing_pass": all(v["timing_pass"] for v in lanes.values()),
                             "worst": worst, "lanes": lanes}
    return {"all_pass": all(v["samples_pass"] and v["timing_pass"] for v in cases.values()),
            "input": input_stats, "ports": edge_stats, "input_ps": TO_CHIP, "deadline_ps": PROBE,
            "frames_per_lane": FRAMES, "data_bits_per_word": WIDTH,
            "source_hex": {k: [word(x) for x in v[0]] for k, v in streams.items()},
            "return_ps": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    args = parser.parse_args()
    try:
        result = analyze(args.trial)
    except (OSError, ValueError) as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(2)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["all_pass"] else 1)
