# SPDX-License-Identifier: Apache-2.0
"""Check asynchronous Ethernet pin transitions from the slow routed model."""

import argparse
from bisect import bisect_right
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
from zipfile import ZipFile

from verify_stream import (
    CASES,
    GOOD,
    HERE,
    LENGTH,
    ROOT,
    SYNC,
    TICK,
    remainder,
    schedule,
)


def transitions(case, raw, edges):
    rows = csv.reader(io.StringIO(raw.decode("ascii")))
    assert next(rows) == ["ps", "pads", "oe"]
    pins = [[] for i in range(8)]
    previous = last = 0
    for index, (time, pads, enable) in enumerate(rows):
        t, p = int(time), int(pads, 16)
        assert t >= last and 0 <= p < 256 and enable == "fe", (case, t, pads, enable)
        if index == 0:
            assert t == 0 and p & 0xE1 == 0
        changed = previous ^ p
        while changed:
            bit = (changed & -changed).bit_length() - 1
            pins[bit].append(t)
            changed &= changed - 1
        last, previous = t, p
    assert last == edges[-1][0] + 2 and previous & 0xE1 == 0
    assert list(zip(pins[0], (1 - i % 2 for i in range(len(pins[0]))))) == edges[:-1], (
        case
    )
    return pins


def span(numbers):
    return [min(numbers), max(numbers)] if numbers else []


def inspect(case, raw):
    frames, edges = schedule(case)
    pins = transitions(case, raw, edges)
    data, clock, valid, done = pins[4:]
    assert len(clock) == 64 * len(frames) and len(done) == 2 * len(frames), case
    assert all(b > a for a, b in zip(clock, clock[1:]))
    setup, hold, latency, width, skew, clear = [], [], [], [], [], []
    accepted, damaged, false_rejects = [], 0, []
    v = 0
    for i, (start, packet) in enumerate(frames):
        slow = case == "skew" and i == 1
        end = start + (round(LENGTH * 10000 / 9999) if slow else LENGTH)
        deadline = frames[i + 1][0] if i + 1 < len(frames) else edges[-1][0]
        rise, fall = done[i * 2 : i * 2 + 2]
        ticks = clock[64 * i : 64 * (i + 1)]
        assert end < ticks[0] < ticks[-1] < rise < rise + TICK < fall < deadline
        state = 0
        for k, sample in enumerate(ticks[::2]):
            j = bisect_right(data, sample)
            assert j == 0 or data[j - 1] < sample, (case, i + 1, "coincident data")
            if j:
                setup.append(sample - data[j - 1])
            if j < len(data):
                hold.append(data[j] - sample)
            state |= (j % 2) << k

        # DONE announces a decision. Read VALID one chip period later.
        # Its edges need not coincide with DONE at the routed pins.
        sample = rise + TICK
        seen = bisect_right(valid, sample) % 2
        expected = remainder(packet[8:])
        good = packet[:8] == SYNC and expected == GOOD
        damaged += int(not good)
        assert seen == (packet[:8] == SYNC and state == GOOD), (case, i + 1, "VALID")
        if state != expected or seen != good:
            assert slow and good and not seen, (case, i + 1, hex(state), hex(expected))
            false_rejects.append([i + 1, f"{state:08x}"])
        # The good path jumps to the common clear routine one clock later.
        assert abs((fall - rise) - (13 + seen) * TICK) < TICK // 2, (
            case,
            i + 1,
            "DONE width",
        )
        if seen:
            on, off = valid[v : v + 2]
            assert abs(on - rise) < TICK and abs(off - fall) < TICK
            assert on < sample < off < deadline
            skew.append(on - rise)
            accepted.append(i + 1)
            v += 2
        latency.append(sample - end)
        width.append(fall - rise)
        clear.append(max(fall, valid[v - 1] if seen else fall) - end)
    assert v == len(valid), (case, "extra VALID transitions")
    return dict(
        frames=len(frames),
        damaged=damaged,
        accepted=len(accepted),
        rejected=len(frames) - len(accepted),
        false_rejects=false_rejects,
        sample_after_end_ps=span(latency),
        last_clear_ps=max(clear),
        done_width_ps=span(width),
        valid_minus_done_rise_ps=span(skew),
        min_crc_setup_ps=min(setup),
        min_crc_hold_ps=min(hold),
        pins_sha256=sha256(raw).hexdigest(),
    )


def check_build(build):
    baseline = json.loads((HERE / "results.json").read_bytes())
    manifest = json.loads(
        (ROOT / "results/build7/census/delay-inputs.json").read_bytes()
    )
    freeze = json.loads((ROOT / "experiments/build7/blind/freeze.json").read_bytes())
    assert build["view"] == "nom_slow_1p08V_125C"
    assert build["spec"] == manifest["views"][build["view"]]
    assert build["physical_sha256"] == freeze["physical_zip"]
    assert build["rig_commit"] == baseline["rig_commit"]
    assert build["programs_sha256"] == baseline["programs_sha256"]
    assert (
        sha256((HERE / "firmware.py").read_bytes()).hexdigest()
        == baseline["firmware_sha256"]
    )
    import firmware

    for image, digest in zip(firmware.images(), build["programs_sha256"], strict=True):
        raw = "".join(f"{word:04x}\n" for word in image).encode()
        assert sha256(raw).hexdigest() == digest


def check_case(case, read, spec):
    assert read(f"{case}/clock.txt") == b"223 194\n"
    lines = read(f"{case}/log").decode().splitlines()
    warnings = lines[:-2]
    assert len(set(warnings)) == len(warnings) == spec["skipped_sections"]
    assert all(
        s.startswith("SDF WARNING:") and s.endswith("TIMINGCHECK not supported.")
        for s in warnings
    )
    assert lines[-2] == "PASS active=4 words=1062" and "$finish called" in lines[-1]
    return inspect(case, read(f"{case}/pins.csv"))


def verify(read, cases, *, archived=False):
    ref = json.loads((HERE / "slow.json").read_bytes())
    assert set(ref["cases"]) == set(CASES)
    build = json.loads(read("build.json"))
    check_build(build)
    if archived:
        assert build == ref["build"]
    for key in ("guarded_sha256", "setup_sha256", "bench_sha256"):
        assert build[key] == ref["build"][key]
    for key, name in (("guarded_sha256", "guarded.sv"), ("setup_sha256", "setup.vh")):
        assert sha256(read("model/" + name)).hexdigest() == build[key]
    for case in cases:
        result = check_case(case, read, build["spec"])
        assert result == ref["cases"][case], (case, "record mismatch", result)
        print(
            case,
            result["frames"],
            "frames,",
            result["accepted"],
            "accepted,",
            result["rejected"],
            "rejected, false rejections",
            result["false_rejects"],
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", help="fresh replay directory")
    parser.add_argument("--case", action="append", choices=CASES)
    args = parser.parse_args()
    if args.folder:
        cases = args.case or [c for c in CASES if (args.folder / c).is_dir()]
        assert cases, "no schedules found"
        verify(lambda name: (args.folder / name).read_bytes(), cases)
    else:
        with ZipFile(HERE / "slow.zip") as z:
            verify(z.read, args.case or CASES, archived=True)


if __name__ == "__main__":
    main()
