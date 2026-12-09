# SPDX-License-Identifier: Apache-2.0
"""Read public RX/TX edges independently of the firmware and simulator."""
from bisect import bisect_right
import csv
import json
from pathlib import Path

BIT_PS = 52_083_333
A, B = 0xA53C, 0x96E1
# Expected requests and replies are independent of the stimulus generator.
CASES = (
    ("read-a", 0x20, A), ("bad-crc", 0x20, None), ("retry-a", 0x20, A),
    ("bad-address", 0x22, None), ("retry-b", 0x21, B),
    ("missing-trailer", 0x21, None), ("retry-short", 0x20, A),
    ("extra-zero", 0x20, None), ("retry-long", 0x21, B),
    ("old-gap", 0x20, A), ("excess-gap", 0x20, None), ("retry-gap", 0x20, A),
    ("counter-ff", 0x23, 0x00FF), ("bad-counter-crc", 0x23, None),
    ("counter-carry", 0x23, 0x0100), ("counter-next", 0x23, 0x0101),
    ("old-fast", 0x20, A), ("old-slow", 0x20, A),
)


def require(test, where):
    if not test:
        raise ValueError(where)


def residue(data):
    # Use a normal (left-shifting) polynomial with reflected input, unlike
    # the right-shifting recurrence implemented in the DUT and stimulus.
    state = 0xFFFF
    for byte in data:
        for i in range(8):
            carry = ((state >> 15) ^ (byte >> i)) & 1
            state = ((state << 1) & 0xFFFF) ^ (0x8005 if carry else 0)
    return int(f"{state:016b}"[::-1], 2)


def decode(edges, period, name):
    """Decode 8N2 and reject extra edges in or between any sampled bits."""
    index, payload, starts = 0, bytearray(), []
    while index < len(edges):
        t = edges[index]
        starts.append(t)
        # Every edge toggles a line initially at idle high.
        bits = [1 ^ (bisect_right(edges, t + (2 * i + 1) * period // 2) & 1)
                for i in range(11)]
        require(bits[0] == 0 and bits[-2:] == [1, 1], name + " start/stop")
        payload.append(sum(b << i for i, b in enumerate(bits[1:9])))
        for i, b in enumerate(bits):
            if b != (1 if i == 0 else bits[i-1]):
                require(index < len(edges) and abs(edges[index] - t - i*period) < period // 50,
                        name + " transitions")
                index += 1
        if index < len(edges):
            require(edges[index] - t >= 11 * period - period // 50, name + " stop width")
    return bytes(payload), starts


def check(rows, windows, cases):
    require(len(windows) == len(cases), "case count")
    require(rows[0][0:2] == (0, 255) and rows[-1][1] == 255, "idle boundaries")
    rx, tx = [], []
    previous, last_t = 255, -1
    for t, pads, oe, status in rows:
        require(t > last_t, "non-increasing trace time")
        require(oe == 2 and pads & 0xFC == 0xFC, "pin ownership")
        require(status >> 5 == 1, "running state")
        if (previous ^ pads) & 1:
            rx.append(t)
        if (previous ^ pads) & 2:
            tx.append(t)
        previous, last_t = pads, t
    require(not any(t < windows[0]["start_ps"] for t in rx + tx), "early activity")
    observed = []
    for i, (name, address, value) in enumerate(cases):
        win = windows[i]
        start, end = win["start_ps"], win["end_ps"]
        limit = windows[i+1]["start_ps"] if i+1 < len(windows) else last_t
        period = {"old-gap": 52_075_000, "old-fast": 51_650_000,
                  "old-slow": 52_150_000}.get(name, BIT_PS)
        gap = {"old-gap": 4_750_000, "excess-gap": 22*BIT_PS}.get(name, 0)
        require(win["name"] == name and win["period_ps"] == period and win["gap_ps"] == gap,
                name + " host configuration")
        request, starts = decode([t for t in rx if start <= t < limit], period, name + " RX")
        body = bytes([0x11, 3, 1, address, 0, 1])
        expected = body + residue(body).to_bytes(2, "little")
        if name in ("bad-crc", "bad-counter-crc"):
            expected = expected[:-1] + bytes([expected[-1] ^ 1])
        elif name == "missing-trailer":
            expected = body
        elif name == "extra-zero":
            expected += b"\0"
            require(residue(expected) == 0, "extra byte must keep zero residue")
        require(request == expected and request.hex() == win["request"], name + " request")
        require(starts == [start + 1 + k*11*period + (gap if k >= 6 else 0)
                           for k in range(len(expected))], name + " RX timing")
        require(end == start + len(expected)*11*period + gap, name + " request end")
        response, response_starts = decode([t for t in tx if start <= t < limit],
                                           BIT_PS, name + " TX")
        delay = None
        if value is None:
            require(not response and limit-end >= 44*BIT_PS, name + " expected silence")
        else:
            require(len(response) == 7 and response[:5] == b"\x11\x03\x02"+value.to_bytes(2,"big"),
                    name + " response")
            require(residue(response) == 0, name + " reply CRC")
            delay = response_starts[0] - end
            require(77*BIT_PS <= 2*delay <= 220*BIT_PS, name + " frame spacing")
            require(all(b-a <= 12*BIT_PS for a,b in zip(response_starts,response_starts[1:])),
                    name + " reply character spacing")
            require(limit-response_starts[-1] >= 11*BIT_PS, name + " final stop")
        observed.append(dict(case=name, rx=request.hex(), tx=response.hex(), delay_ps=delay))
    return observed


def verify(directory, *, counter_only=False):
    cases = CASES[12:15] if counter_only else CASES
    with (directory / "pins.csv").open() as f:
        reader = csv.reader(f)
        require(next(reader) == ["ps", "pads", "oe", "status"], "CSV header")
        rows = [(int(t), int(p,16), int(oe,16), int(status,16)) for t,p,oe,status in reader]
    windows = json.loads((directory / "windows.json").read_text())
    require(residue(b"123456789") == 0x4B37, "CRC check vector")
    observed = check(rows, windows, cases)
    # Change a TX edge in the first reply and corrupt a direction bit.
    controls = {}
    first_tx = next(i for i,r in enumerate(rows) if not r[1] & 2)
    for key, column in (("TX edge",1), ("pin ownership",2)):
        altered = rows.copy()
        item = list(altered[first_tx])
        item[column] ^= 2
        altered[first_tx] = tuple(item)
        try:
            check(altered, windows, cases)
        except ValueError as ex:
            controls[key] = str(ex)
        else:
            raise ValueError("accepted corrupted " + key)
    replies = sum(bool(r["tx"]) for r in observed)
    return dict(suite="counter" if counter_only else "full", replies=replies, rejections=len(observed)-replies,
                rows=len(rows), controls=controls, observed=observed)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--counter-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify(args.directory, counter_only=args.counter_only), indent=2))
