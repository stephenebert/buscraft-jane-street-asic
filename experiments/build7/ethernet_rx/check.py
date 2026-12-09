# SPDX-License-Identifier: Apache-2.0
"""Check traces without importing the assembler, stimulus, or DUT model."""

import bisect
import csv
import json
from pathlib import Path
import sys

if not __debug__:
    raise RuntimeError("Checks require assertions enabled")


def ethernet_residue(data):
    # Long division in normal bit order, with wire byte order LSB first.
    residue = 0xFFFFFFFF
    for byte in data:
        for bit in range(8):
            feedback = (residue >> 31) ^ (byte >> bit & 1)
            residue = (residue << 1) & 0xFFFFFFFF
            if feedback:
                residue ^= 0x04C11DB7
    return residue == 0xC704DD7B


def decode(rows, spec, single, inspect_damage=False):
    times = [r[0] for r in rows]
    pads = [r[1] for r in rows]

    def read(t):
        i = bisect.bisect_right(times, t) - 1
        return pads[i] if i >= 0 else 0

    def rising(bit):
        mask = 1 << bit
        return [t for (t, p), old in zip(rows, [0] + pads) if p & mask and not old & mask]

    def falling(bit):
        mask = 1 << bit
        return [t for (t, p), old in zip(rows, [0] + pads) if not p & mask and old & mask]

    expected = bytes.fromhex(spec["packet"])
    wire_bits = [(v >> i) & 1 for v in expected for i in range(8)]
    assert len(wire_bits) == 576
    # Verify both halves of every input bit at their nominal centers.
    for i, bit in enumerate(wire_bits):
        for phase, desired in [(25_000, 1 - bit), (75_000, bit)]:
            at = spec["start"] + round(
                (100_000 * i + phase) * 1_000_000 / (1_000_000 + spec["ppm"])
            )
            assert read(at) & 1 == desired, ("stimulus", i, at)
    strobes = rising(2)
    assert len(strobes) == 576, ("strobe count", len(strobes))
    recovered, misaligned = [], []
    for i, (t, bit) in enumerate(zip(strobes, wire_bits)):
        value = read(t + 10_000)
        assert value & 4, ("strobe width", i)
        recovered.append((value >> 3) & 1)
        if not inspect_damage:
            assert recovered[-1] == bit, ("sample", i)
        assert value >> 4 & 1 == int(i % 16 < 8), ("byte turn", i)
        mid = spec["start"] + round((i * 100_000 + 50_000) * 1_000_000 / (1_000_000 + spec["ppm"]))
        if not 30_000 < t - mid < 150_000:
            misaligned.append((i, t - mid))
            assert inspect_damage, ("alignment", i, t - mid)
    dt = [b - a for a, b in zip(strobes, strobes[1:])]
    result = dict(strobes=len(strobes), min_interval_ps=min(dt), max_interval_ps=max(dt))
    if inspect_damage:
        result["misaligned"] = misaligned
        result["wrong_bits"] = [i for i, (a, b) in enumerate(zip(wire_bits, recovered)) if a != b]
        assert result["wrong_bits"] and min(result["wrong_bits"]) >= 64
        expected = bytes(
            sum(b << k for k, b in enumerate(recovered[i : i + 8])) for i in range(0, 576, 8)
        )
    if single:
        return result
    ready = rising(1)
    done = rising(7)
    marks = rising(6)
    if expected[:8] != b"\x55" * 7 + b"\xd5":
        assert not ready and not done and not marks, "malformed delimiter reached CRC"
        return dict(result, decision="header rejected")
    assert len(done) == len(ready) == 1, (ready, done)
    assert strobes[-1] < ready[0] < done[0], "handshake order"
    assert len(falling(1)) == len(falling(7)) == 1, "handshake glitch"
    release = falling(1)[0]
    assert done[0] + 40_000 < release < falling(7)[0], "premature release"
    starts = [t for t in marks if t < done[0] - 20_000]
    assert len(starts) == 64 and starts[0] > ready[0], ("byte count", len(starts))
    data = bytearray()
    stops = falling(6)
    for t, stop in zip(starts, stops, strict=False):
        # SET high, 8 four-clock steps, then SET low, 33 periods in total.
        assert 650_000 < stop - t < 670_000, "byte strobe duration"
        assert read(t + 30000) & 64 and read(t + 610000) & 64 and not read(t + 675000) & 64
        data.append(sum(((read(t + 60000 + j * 80000) >> 5) & 1) << j for j in range(8)))
    assert data == expected[8:], (
        "wrong byte",
        next(i for i, (a, b) in enumerate(zip(data, expected[8:])) if a != b),
    )
    verdict = read(done[0] + 40000)
    accepted = bool(verdict & 64)
    assert verdict & 128 and verdict & 2 and accepted == ethernet_residue(data), (
        "on-chip FCS decision"
    )
    assert accepted == (spec["damage"] == "none" and not inspect_damage), "corruption control"
    assert len(marks) == len(stops) == 64 + int(accepted), "verdict pulse count"
    if accepted:
        assert abs(marks[-1] - done[0]) < 20_000, "verdict skew"
    assert all(p & 0xC2 == verdict & 0xC2 for t, p in rows if done[0] + 40_000 <= t < release), (
        "unstable verdict"
    )
    assert pads[-1] & 0xC2 == 0, "handshake not released"
    return dict(
        result,
        decision="accept" if accepted else "bad FCS",
        bytes=len(data),
        crc_time_ps=done[0] - ready[0],
        frame=data.hex(),
    )


def check(folder, survey=False, inspect_trial=None):
    table = json.loads((folder / "trials.json").read_text())
    single = not (folder / "1.hex").exists()
    spacing = table["spacing"]
    rows = [[] for _ in table["trials"]]
    seen = []
    previous = 0
    last = -1
    with (folder / "pins.csv").open() as f:
        reader = csv.reader(f)
        assert next(reader) == ["ps", "pads", "oe"]
        for t, p, oe in reader:
            t, p, oe = int(t), int(p, 16), int(oe, 16)
            assert t >= last and oe == (0x1C if single else 0xFE)
            if (p ^ previous) & 1:
                seen.append((t, p & 1))
            previous, last = p, t
            rows[min(t // spacing, len(rows) - 1)].append((t, p))
    edges = [
        tuple(map(int, line.split())) for line in (folder / "edges.txt").read_text().splitlines()
    ]
    assert seen == edges[:-1] and last == edges[-1][0] + 2, "input trace"
    output = []
    for i, (segment, spec) in enumerate(zip(rows, table["trials"])):
        try:
            output.append(decode(segment, spec, single, i == inspect_trial))
        except AssertionError as exc:
            if (
                survey
                and single
                and exc.args
                and isinstance(exc.args[0], tuple)
                and exc.args[0][0] in ("sample", "strobe count", "alignment", "byte turn")
            ):
                output.append(dict(failure=exc.args[0]))
                continue
            raise AssertionError(f"{folder} trial {i}: {exc}") from exc
    return output


if __name__ == "__main__":
    assert __debug__
    for name in sys.argv[1:]:
        directory = Path(name)
        result = check(directory)
        print(name, [v.get("decision", v["strobes"]) for v in result])
        (directory / "checked.json").write_text(json.dumps(result, indent=2) + "\n")
