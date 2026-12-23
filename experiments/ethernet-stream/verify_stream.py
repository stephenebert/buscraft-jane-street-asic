# SPDX-License-Identifier: Apache-2.0
"""Check the Manchester stimulus, 32-bit CRC state and verdict on the public pins."""

import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import random
import sys
from zipfile import ZipFile
import zlib

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/ethernet-burst"))
from verify import (  # noqa: E402
    CASES as ORIGINAL,
    LENGTH,
    PERIOD,
    schedule as original_schedule,
    stimulus,
)

if not __debug__:
    raise RuntimeError("Verification requires assertions")

DEFAULT = [*ORIGINAL, "mixed", "phases", "skew"]
CASES = [*DEFAULT, "random256"]
SYNC = b"\x55" * 7 + b"\xd5"
TICK = 20_000  # All timestamps in ps
GOOD = 0xDEBB20E3
DAMAGE = ("header", "payload", "fcs", "preamble", "delimiter")


def select_cases(requested, long):
    names = list(requested or DEFAULT)
    if long and "random256" not in names:
        names.append("random256")
    if len(set(names)) != len(names) or not set(names) <= set(CASES):
        raise ValueError("Select distinct schedules from " + ", ".join(CASES))
    return names


def packets(case):
    """Change both unicast MAC addresses and the 46-byte payload on every frame."""
    count = {"mixed": 64, "phases": 16, "random256": 256}[case]
    rng = random.Random(0xBC710000 + count)
    damage_index = 0
    for i in range(count):
        body = b"\x02" + rng.randbytes(5) + b"\x06" + rng.randbytes(5)
        body += b"\x88\xb5" + rng.randbytes(46)
        packet = bytearray(SYNC + body + zlib.crc32(body).to_bytes(4, "little"))
        if case in ("mixed", "phases"):
            # Four good and four damaged in each group of eight, including consecutive errors.
            damage = "none"
            if i % 8 in (1, 3, 4, 6):
                damage = DAMAGE[damage_index % len(DAMAGE)]
                damage_index += 1
        else:
            damage = rng.choice(DAMAGE + ("none",) * 5)
        # Choose one wire bit to flip after computing the original FCS.
        # Keep bit zero high so idle runs continuously into the first half-bit.
        if damage != "none":
            lo, hi = {
                "preamble": (1, 56),
                "delimiter": (56, 64),
                "header": (64, 176),
                "payload": (176, 544),
                "fcs": (544, 576),
            }[damage]
            bit = rng.randrange(lo, hi)
            packet[bit // 8] ^= 1 << (bit % 8)
        yield bytes(packet), damage


def schedule(case):
    if case in ORIGINAL:
        return original_schedule(case)
    frames, edges = [], []
    if case == "skew":
        for i, ppm in enumerate((0, -100, 0)):
            start = 2_018_000 + i * 80_000_000
            trial = stimulus.Trial(101, ppm=ppm)
            frames.append((start, stimulus.frame(trial)))
            edges.extend((start + t, v) for t, v in stimulus.signal(trial))
        return frames, edges + [(242_018_000, 0)]
    start = 2_003_000
    for packet, _ in packets(case):
        frames.append((start, packet))
        level = 0
        t = start
        for byte in packet:
            for i in range(8):
                bit = (byte >> i) & 1
                for value in (1 - bit, bit):
                    if level != value:
                        edges.append((t, value))
                        level = value
                    t += 50_000
        assert t == start + LENGTH
        if level:
            edges.append((t, 0))
        start += PERIOD + (5000 if case == "phases" else 0)
    edges.append((start, 0))
    return frames, edges


def remainder(data):
    """Divide in normal bit order independently of the zlib stimulus generator."""
    state = 0xFFFFFFFF
    for byte in data:
        for i in range(8):
            feedback = (state >> 31) ^ ((byte >> i) & 1)
            state = (state << 1) & 0xFFFFFFFF
            if feedback:
                state ^= 0x04C11DB7
    return int(f"{state:032b}"[::-1], 2)


def inspect(case, raw):
    frames, edges = schedule(case)
    damage = (
        ["none"] * len(frames)
        if case in ORIGINAL or case == "skew"
        else [d for _, d in packets(case)]
    )
    rows = csv.reader(io.StringIO(raw.decode("ascii")))
    assert next(rows) == ["ps", "pads", "oe"]
    zero, initial, oe = next(rows)
    prev = int(initial, 16)
    assert zero == "0" and oe == "fe" and 0 <= prev < 32 and not prev & 1
    last = data_changed = 0
    wire, clock, valid, done, bits = [], [], [], [], []
    for t, pads, oe in rows:
        t, p = int(t), int(pads, 16)
        assert t >= last and 0 <= p <= 255 and oe == "fe", (case, t, pads, oe)
        change = prev ^ p
        if change & 1:
            wire.append((t, p & 1))
        if change & 0xFE:
            assert t % TICK == TICK // 2, ("off-clock output", t)
        if change & 16:
            data_changed = t
        if change & 32:
            clock.append(t)
            if p & 32:
                assert t - data_changed >= TICK, ("CRC data setup", t)
                bits.append((p >> 4) & 1)
        if change & 64:
            valid.append(t)
        if change & 128:
            done.append(t)
        last, prev = t, p
    assert wire == edges[:-1], (case, "incorrect Manchester input")
    assert last == edges[-1][0] + 2 and not prev & 0xE1, (case, "capture end")
    assert len(clock) == 64 * len(frames) and len(bits) == 32 * len(frames), (
        case,
        "CRC clocks",
        len(clock),
        len(bits),
    )
    assert len(done) == 2 * len(frames), (case, "DONE edges", len(done))
    expected_valid, accepted, events = [], [], []
    for i, (start, packet) in enumerate(frames):
        slow = case == "skew" and i == 1
        end = start + (round(LENGTH * 10000 / 9999) if slow else LENGTH)
        ticks = clock[64 * i : 64 * (i + 1)]
        rise, fall = done[2 * i : 2 * i + 2]
        times = [*ticks, rise, fall]
        assert end < ticks[0] and fall <= end + 9_000_000, (
            case,
            i + 1,
            "window",
            times,
        )
        assert all(b - a >= TICK for a, b in zip(times, times[1:])), (
            case,
            i + 1,
            "pulse timing",
            times,
        )
        value = sum(bits[32 * i + k] << k for k in range(32))
        expected = remainder(packet[8:])
        ok = packet[:8] == SYNC and expected == GOOD
        assert ok == (damage[i] == "none"), ("stimulus", case, i + 1)
        if slow:
            # Reproduce the known false rejection. The sender's FCS is good.
            assert ok and value != expected, (case, "expected sampling failure")
            ok = False
        else:
            assert value == expected, (
                case,
                i + 1,
                "CRC state",
                hex(value),
                hex(expected),
            )
        if ok:
            expected_valid.extend((rise, fall))
            accepted.append(i + 1)
        events.append(
            dict(
                frame=i + 1,
                damage=damage[i],
                **(
                    {
                        "rate_ppm": -100,
                        "correct_remainder": f"{expected:08x}",
                        "false_rejection": True,
                    }
                    if slow
                    else {}
                ),
                remainder=f"{value:08x}",
                first_clock_ps=ticks[0],
                done_ps=rise,
                clear_ps=fall,
                latency_ps=rise - end,
            )
        )
    assert valid == expected_valid, (
        case,
        "VALID must overlap exactly the good DONE pulses",
    )
    return dict(
        frames=len(frames),
        accepted=accepted,
        rejected=len(frames) - len(accepted),
        events=events,
        pins_sha256=sha256(raw).hexdigest(),
    )


def verify(folder, requested=None, long=False):
    saved = json.loads((folder / "results.json").read_text())
    names = saved["cases"].keys()
    assert names and set(names) <= set(CASES)
    assert not saved["gates_sha256"] or saved["gates_sha256"].keys() == names
    assert (
        saved["firmware_sha256"]
        == sha256((HERE / "firmware.py").read_bytes()).hexdigest()
    )
    # Reassemble with the present checkout too. The simulator uses the
    # original assembler, so this also checks that the two agree.
    import firmware

    images = firmware.images()
    assert [len(image) for image in images] == saved["words"]
    for digest, image in zip(saved["programs_sha256"], images, strict=True):
        raw = "".join(f"{word:04x}\n" for word in image).encode()
        assert sha256(raw).hexdigest() == digest
    if folder.resolve() == HERE:
        assert set(names) == set(CASES) and saved["gates_sha256"]
    selected = select_cases(requested, long) if requested or long else list(names)
    with ZipFile(folder / "captures.zip") as z:
        assert sorted(z.namelist()) == sorted(name + ".csv" for name in names)
        for case in selected:
            result = inspect(case, z.read(case + ".csv"))
            assert result == saved["cases"][case], (case, "record mismatch")
            if saved["gates_sha256"]:
                assert result["pins_sha256"] == saved["gates_sha256"][case], case
            latency = [e["latency_ps"] for e in result["events"]]
            print(
                case,
                "accepted",
                len(result["accepted"]),
                "of",
                result["frames"],
                "DONE latency in ps",
                min(latency),
                "to",
                max(latency),
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    parser.add_argument("--case", action="append", help="one schedule, repeatable")
    parser.add_argument("--long", action="store_true", help="require random256 too")
    args = parser.parse_args()
    verify(args.folder, args.case, args.long)


if __name__ == "__main__":
    main()
