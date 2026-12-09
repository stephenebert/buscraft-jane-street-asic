# SPDX-License-Identifier: Apache-2.0
"""Score pad and output-enable samples independently of the firmware."""
import argparse
import csv
from itertools import groupby
from pathlib import Path

from examples.build7.bridge.decode import crc8, line, msb, pulses, require
from examples.build7.mailbox.decode import decode_uart


def score(rows, test, phase):
    pads, enables = bytearray(), bytearray()
    for _, _, time, pins, oe in rows:
        if not pads:
            start = int(time)
            require(start % 80_000 == phase*20_000 + 10_000, "start phase")
        require(int(time) == start + 20_000*len(pads), "missing sample")
        pads.append(int(pins, 16))
        enables.append(int(oe, 16))
    require(set(enables) == {0x80, 0x88}, "pin ownership")
    windows = pulses(line(pads, 6), 0)
    clocks = pulses(line(pads, 5))
    drives = pulses(line(enables, 3))
    mosi, miso = line(pads, 2), line(pads, 3)
    gap = 625 if test == -1 else 25
    requests = [0xc7, 0x35] if test > 0 else [(197*i+71) % 256 for i in range(256)]
    require(len(windows) == len(requests), "select count")
    require(windows[0][0] == 100 and len(pads) == windows[-1][1] + 3000, "capture bounds")
    expected = bytearray()
    release = []
    pos = 0
    for i, (begin, end) in enumerate(windows):
        short = test > 0 and i == 0
        width = 8 if short else 16
        require(end-begin == (400 + test if short else 875), "CS width")
        require(i == 0 or begin-windows[i-1][1] == gap, "CS high gap")
        burst = clocks[pos:pos+width]
        pos += width
        require(len(burst) == width, "SCK count")
        for j, (rise, fall) in enumerate(burst):
            require(rise == begin+25+50*j+50*(j >= 8) and fall-rise == 25, "SCK edges")
        rises = [r for r, _ in burst]
        value = msb(mosi, rises[:8])
        require(value == requests[i] and msb(mosi, rises[8:]) == 0, "host request")

        # The next OE pulse either spans every clock or starts in a later frame.
        if len(release) == len(drives) or drives[len(release)][0] >= end:
            require(test == 0, "declined request outside overload")
            continue
        on, off = drives[len(release)]
        require(begin <= on < rises[0] and end <= off <= end+10, "partial or held MISO")
        release.append(off-end)
        if not short:
            require(all(miso[t-1] == miso[t] == miso[t+1] for t in rises[8:]), "MISO unstable")
            require(msb(miso, rises[8:]) == crc8(value), "MISO CRC")
        expected.extend((value, crc8(value)))
    require(pos == len(clocks) and len(release) == len(drives), "stray clock or drive")
    tx = line(pads, 7)
    require(decode_uart(tx) == expected, "UART byte, order or checksum mismatch")
    require(all(tx[-500:]), "UART did not drain")
    return {"accepted": len(release), "declined": len(windows)-len(release),
            "uart_bytes": len(expected), "max_release_cycles": max(release)}


def check(path):
    cases = [(-1, 0), (0, 0)] + [(tail, p) for tail in range(1, 41) for p in range(4)]
    results = []
    with path.open() as f:
        groups = groupby(csv.reader(f), lambda r: (int(r[0]), int(r[1])))
        for case in cases:
            key, rows = next(groups, (None, None))
            require(key == case, "missing or reordered case")
            try:
                results.append(score(rows, *case))
            except ValueError as e:
                raise ValueError(f"case {case}: {e}") from e
        require(next(groups, None) is None, "extra cases")
    require(results[1]["declined"] > 0, "overload was not exercised")
    tails = results[2:]
    return {"gap_625": results[0], "gap_25": results[1],
            "tails": {"cases": len(tails), "uart_bytes": sum(r["uart_bytes"] for r in tails),
                      "max_release_cycles": max(r["max_release_cycles"] for r in tails)}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    print(check(parser.parse_args().capture))
