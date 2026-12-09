# SPDX-License-Identifier: Apache-2.0
"""Decode sampled pins without using the assembler, RTL state or firmware."""
import argparse
import csv
from itertools import groupby
import json
from pathlib import Path

from examples.build7.bridge.decode import crc8, line, msb, pulses, require
from examples.build7.mailbox.decode import decode_uart


def check_pair(rows, test, phase, old):
    times, values, enables = zip(*[(int(t), int(p, 16), int(e, 16)) for _, _, t, p, e in rows])
    require(all(t == times[0] + i*20_000 for i, t in enumerate(times)), "capture spacing")
    require(times[0] % 80_000 == phase*20_000 + 10_000, "start phase")
    require(set(enables) == ({0, 8, 128, 136} if test == 5 else {128, 136}), "pin ownership")
    select = pulses(line(values, 6), 0)
    clocks = pulses(line(values, 5))
    drive, tx_enable = line(enables, 3), line(enables, 7)
    mosi, miso = line(values, 2), line(values, 3)
    first_bits = {3: 4, 4: 12, 6: 8}.get(test, 16)
    widths = [first_bits, 16] + ([16] if test == 5 else [])
    require(len(select) == len(widths) and len(clocks) == sum(widths), "frame count")
    require(select[0][0] == 100 and len(times) == select[-1][1] + 2000, "observation window")
    require(select[1][0] - select[0][1] == (25, 250, 625, 25, 25, 25, 25)[test], "gap")
    if test == 5:
        # UART had to start inside the rejected frame for this to test late admission.
        start, end = select[1]
        on = tx_enable.index(1)
        require(start + 100 <= on < end and all(tx_enable[on:]), "UART restart")
        require(select[2][0] - end == 1000, "retry delay")
        require(0 in line(values, 7)[on:end], "consumer inactive during rejected frame")

    expected_windows = []
    for i, ((start, end), width) in enumerate(zip(select, widths)):
        burst, clocks = clocks[:width], clocks[width:]
        rises = [a for a, _ in burst]
        require(end - start == width*50 + (4 if width == 8 else 25) + 50*(width > 8), "select width")
        for j, (rise, fall) in enumerate(burst):
            require(rise == start + 25 + 50*j + 50*(j >= 8) and fall-rise == 25, "SPI clock")
        value = 0x35 if i else 0xC7
        require(msb(mosi, rises) == (value << 8) >> (16-width), "host bits")
        if test == 5 and i == 1:
            require(not any(drive[start:end]), "accepted part of a rejected frame")
            continue
        if old and i == 1:
            require(not drive[rises[0]] and all(drive[end:]), "missing legacy late drive")
            continue
        expected_windows.append((start, end))
        require(all(drive[t] for t in rises), "missing MISO drive")
        if width > 8:
            require(all(miso[t-1] == miso[t] == miso[t+1] for t in rises[8:]), "unstable MISO")
            require(msb(miso, rises[8:]) == crc8(value) >> (16-width), "MISO CRC bits")

    forwarded = decode_uart(line(values, 7))
    if old:
        require(forwarded == bytes([0xC7, crc8(0xC7), 0x40, crc8(0x40)]), "legacy wrong pair")
        return None
    requests = [0x35] if test == 3 else [0xC7, 0x35]
    require(forwarded == bytes(b for v in requests for b in (v, crc8(v))), "UART payload or CRC")
    live = pulses(drive)
    require(len(live) == len(expected_windows), "stray MISO activity")
    delays = []
    for (start, end), (on, off) in zip(expected_windows, live):
        require(start <= on < start+25 and end <= off <= end+10, "MISO ownership window")
        delays.append(off-end)
    return max(delays)


def check(folder):
    delays = []
    for old, name in [(True, "original"), (False, "repaired")]:
        cases = [(1, 0)] if old else [(i, p) for i in range(7) for p in range(4)]
        with (folder / name / "pins.csv").open() as f:
            groups = groupby(csv.reader(f), lambda r: (int(r[0]), int(r[1])))
            for expected in cases:
                key, rows = next(groups, (None, None))
                require(key == expected, "test order or missing phase")
                try:
                    delay = check_pair(rows, *key, old)
                except ValueError as error:
                    raise ValueError(f"{name}, case {key}: {error}") from error
                if not old:
                    delays.append(delay)
            require(next(groups, None) is None, "unexpected trailing cases")
    return {"old_5us": "40 c7, drive held for at least 40 us", "paired_requests": 12,
            "aborted_input": 4, "aborted_reply": 4, "full_then_retry": 4, "short_turnaround": 4,
            "max_release_cycles": max(delays)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(check(parser.parse_args().folder), indent=2))
