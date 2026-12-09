# SPDX-License-Identifier: Apache-2.0
"""Inject errors into temporary in-memory copies of the public-pin recordings."""

import argparse
from bisect import bisect_right
import json
from pathlib import Path

if __package__:
    from .audit import BOUNDS, TICK, Wire, decode, load_events, require
else:
    from audit import BOUNDS, TICK, Wire, decode, load_events, require


def change(events, column, mask, start, end, value):
    """Set just the selected bits over [start, end), preserving all other transitions."""
    times = [row[0] for row in events]
    result = []
    for t in sorted(set(times) | {start, end}):
        row = list(events[bisect_right(times, t) - 1])
        row[0] = t
        if start <= t < end:
            row[column] = (row[column] & ~mask) | (value & mask)
        result.append(tuple(row))
    require(result != events, "control changed no data")
    return result


def move_can(events, delta):
    """Translate the whole first CAN exchange, including all four loopback pins."""
    times = [row[0] for row in events]
    require(
        all(
            events[i][1] & 1 == 1
            for i in range(len(events))
            if BOUNDS[1] - abs(delta) <= times[i] < BOUNDS[1]
        ),
        "CAN shift outside round",
    )
    shifted = {t + delta for t in times if 0 < t + delta < BOUNDS[1] and t < BOUNDS[1]}
    result = []
    for t in sorted(set(times) | shifted):
        row = list(events[bisect_right(times, t) - 1])
        row[0] = t
        if t < BOUNDS[1]:
            before = events[bisect_right(times, max(0, t - delta)) - 1]
            for col in (1, 2, 3):
                row[col] = (row[col] & 0xE0) | (before[col] & 0x1F)
        result.append(tuple(row))
    return result


def controls(path, require_drive=False):
    events = load_events(path)
    result = decode(events, require_drive)
    errors = {}

    def expect(name, altered, reason):
        try:
            decode(altered, require_drive)
        except ValueError as exc:
            if reason != str(exc):
                raise ValueError(f"{name} failed for an unexpected reason: {exc}") from exc
            errors[name] = str(exc)
        else:
            raise ValueError(f"undetected error in {name}")

    valid, bad = result["valid"], result["malformed"]
    lo, hi = valid["can"]["ack_low_ps"]
    expect("missing ACK", change(events, 3, 1, lo, hi, 0), "CAN ACK decision")
    expect(
        "ACK escapes slot",
        change(events, 3, 1, valid["can"]["ack_slot_ps"][0] - 1, hi, 1),
        "CAN ACK outside slot",
    )
    t = bad["can"]["sample_ps"]
    expect(
        "bad CRC acknowledged",
        change(events, 3, 1, t - 50 * TICK, t + 50 * TICK, 1),
        "CAN ACK decision",
    )
    expect("driven high", change(events, 2, 1, lo, hi, 1), "driven-high bus")
    expect("clock driven by device", change(events, 3, 64, lo, hi, 64), "loopback or SCL ownership")
    t = bad["lin"]["end_ps"] + 100 * TICK
    expect("bad PID answered", change(events, 3, 32, t, t + 2083 * TICK, 32), "LIN answered bad parity")
    # The known valid checksum is 0x89. Raise bit one for a complete byte
    # with valid framing and exactly one incorrect checksum bit.
    start = valid["lin"]["byte_starts_ps"][-1]
    expect(
        "wrong enhanced checksum",
        change(events, 3, 32, start + 3125 * TICK, start + 3 * 2083 * TICK, 0),
        "LIN enhanced checksum",
    )
    # A single picosecond of rogue drive in the middle of a released LIN bit.
    t = valid["lin"]["byte_starts_ps"][0] + 3 * 2083 * TICK + 26000000
    expect("one ps LIN spike", change(events, 3, 32, t, t + 1, 32), "LIN bit stability")
    clocks = Wire(events, 1, 6).pulses(0, "SCL")
    expect(
        "wrong readback",
        change(events, 3, 128, clocks[49][0] + 10 * TICK, clocks[50][0] + 10 * TICK, 0),
        "SMBus response",
    )
    expect(
        "bad command acknowledged",
        change(events, 3, 128, clocks[65 + 17][0] + 10 * TICK, clocks[65 + 18][0] + 10 * TICK, 128),
        "SMBus ACK decision",
    )
    t = clocks[46][1] + 100 * TICK
    expect("one ps SDA spike", change(events, 3, 128, t, t + 1, 0), "SMBus START and STOP")
    expect("sequential traffic", move_can(events, 45_000 * TICK), "transactions never overlapped")
    if require_drive:
        staggered = move_can(events, 10_000 * TICK)
        valid_staggered = decode(staggered)["valid"]
        require(
            valid_staggered["transaction_overlap_ps"] > 0 and valid_staggered["drive_overlap_ps"] == 0,
            "overlap control stimulus",
        )
        expect("aligned drive missing", staggered, "successful responses never drove low together")
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--require-drive", action="store_true")
    args = parser.parse_args()
    print(json.dumps(controls(args.path, args.require_drive), indent=2))
