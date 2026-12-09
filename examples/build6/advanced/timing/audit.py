# SPDX-License-Identifier: Apache-2.0
"""Decode three concurrent buses directly from picosecond pad events."""

import argparse
from bisect import bisect_left, bisect_right
import csv
import json
from pathlib import Path

TICK = 25_000
BOUNDS = (0, 150_000 * TICK, 300_000 * TICK, 452_000 * TICK)
ROUNDS = ("valid", "malformed", "recovery")
REQUESTS = (
    (0x123, 0xAD, 0x92, [0x90, 0xAE, 0x3F]),
    (0x123, 0xAD, 0xD2, [0x91]),
    (0x73F, 0xFF, 0x61, [0x7E, 0x16, 0x4D]),
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def load_events(path):
    events = []
    with Path(path).open(newline="") as source:
        reader = csv.reader(source)
        require(next(reader, None) == ["t_ps", "host", "po", "oe"], "event header")
        for row in reader:
            require(len(row) == 4, "event field count")
            t = int(row[0])
            require(0 <= t <= BOUNDS[-1] and (not events or t >= events[-1][0]), "time order")
            if events and t == events[-1][0]:
                events.pop()  # Only the settled value lasts any simulated time.
            events.append((t, *row[1:]))
    require(events and events[0][0] == 0 and events[-1][0] == BOUNDS[-1], "capture bounds")
    return [(t, int(h, 16), int(o, 16), int(e, 16)) for t, h, o, e in events]


class Wire:
    """A binary level over a half-open time window, plus the times it toggles."""

    def __init__(self, rows, column, bit):
        self.start = rows[0][0]
        self.end = rows[-1][0]
        self.initial = previous = (rows[0][column] >> bit) & 1
        self.edges = []
        for row in rows[1:-1]:
            value = (row[column] >> bit) & 1
            if previous != value:
                self.edges.append(row[0])
            previous = value

    def at(self, t):
        require(self.start <= t < self.end, "sample outside recording")
        return self.initial ^ (bisect_right(self.edges, t) & 1)

    def gaps(self, t):
        """Distance to the preceding and following transitions or recording boundaries."""
        i = bisect_right(self.edges, t)
        left = self.edges[i - 1] if i else self.start
        right = self.edges[i] if i < len(self.edges) else self.end
        return t - left, right - t

    def between(self, a, b):
        return self.edges[bisect_left(self.edges, a) : bisect_left(self.edges, b)]

    def pulses(self, level, label):
        require(self.initial != level and len(self.edges) % 2 == 0, label + " idle state")
        return list(zip(self.edges[::2], self.edges[1::2]))


def number(bits):
    result = 0
    for bit in bits:
        result = result * 2 + bit
    return result


def can(rows, bad):
    host, strobe, data, flag, feedback_pin, ack = (
        Wire(rows, col, bit) for col, bit in ((1, 0), (2, 1), (2, 2), (2, 3), (2, 4), (3, 0))
    )
    require(host.initial == 1 and host.edges, "missing CAN request")
    start = pos = host.edges[0]
    period = 320 * TICK
    raw, centers = [], []
    last, run = None, 0
    while len(raw) < 42 or run == 5:
        center = pos + period // 2
        bit = host.at(center)
        require(min(host.gaps(center)) >= period // 2, "CAN host bit width")
        if run == 5:
            require(bit != last, "CAN stuffing")
        else:
            raw.append(bit)
            centers.append(center)
        run = run + 1 if bit == last else 1
        last = bit
        pos += period
    require(host.at(pos) == 1 and host.edges[-1] <= pos, "CAN delimiter or trailer")
    require(raw[0] == 0 and number(raw[12:19]) == 1, "CAN format or DLC")
    checksum = 0
    for bit in raw[:27]:
        feedback = bit ^ (checksum >> 14)
        checksum = ((checksum << 1) & 0x7FFF) ^ (0x4599 if feedback else 0)
    require(number(raw[27:]) ^ checksum == int(bad), "CAN CRC-15 control")

    pulses = strobe.pulses(1, "CAN strobe")
    require(len(pulses) == len(raw), "CAN forwarding count")
    for bit, middle, (a, b) in zip(raw, centers, pulses):
        require(middle <= a < b <= middle + period // 2, "CAN strobe outside source bit")
        require(data.at((a + b) // 2) == bit, "CAN forwarded value")
    # Engine 1 publishes the feedback term from each CRC division on UIO4.
    # The remainder includes the transmitted checksum and vanishes on a valid frame.
    remainder, feedback_edges = 0, 0
    previous = feedback_pin.initial
    for bit, (a, b) in zip(raw, pulses):
        term = bit ^ (remainder >> 14)
        remainder = ((remainder << 1) & 0x7FFF) ^ (0x4599 if term else 0)
        require(feedback_pin.at((a + b) // 2) == term, "CAN CRC feedback")
        if term != previous:
            require(len(feedback_pin.between(a, (a + b) // 2)) == 1, "CAN feedback edge")
            feedback_edges += 1
        previous = term
    require(len(feedback_pin.edges) == feedback_edges, "CAN feedback glitch")
    require((remainder != 0) == bad, "CAN CRC remainder")
    # UIO2 tracks the unstuffed bit. It holds its last level between strobes.
    changes = [i for i, bit in enumerate(raw) if bit != (raw[i - 1] if i else data.initial)]
    require(len(changes) == len(data.edges), "CAN forwarded data glitch")
    for index, t in zip(changes, data.edges):
        require(centers[index] <= t < sum(pulses[index]) // 2, "CAN data edge phase")
    slot = pos + period
    sample = slot + period // 2
    require(flag.at(sample) == int(not bad) and not flag.between(slot, slot + period), "CAN verdict")
    low = ack.pulses(1, "CAN ACK")
    require(len(low) == int(not bad), "CAN ACK decision")
    result = dict(
        start_ps=start,
        end_ps=slot + 2 * period,
        id=number(raw[1:12]),
        data=number(raw[19:27]),
        crc15=number(raw[27:]),
        forwarded_bits=len(raw),
        ack=bool(low),
        ack_slot_ps=[slot, slot + period],
        sample_ps=sample,
    )
    if low:
        a, b = low[0]
        require(slot <= a < sample < b <= slot + period, "CAN ACK outside slot")
        result.update(
            ack_low_ps=[a, b],
            before_sample_ps=sample - a,
            after_sample_ps=b - sample,
            leading_guard_ps=a - slot,
            trailing_guard_ps=slot + period - b,
        )
    return result


def lin(rows, bad):
    owner, drive = Wire(rows, 1, 5), Wire(rows, 3, 5)
    wire = Wire(rows, 4, 5)
    require(owner.initial == 1 and len(owner.edges) >= 3, "LIN header missing")
    brk = owner.edges[0]

    def header_tick(index):
        return brk + round(index * 6250 / 3) * TICK

    def header_byte(index):
        return number([owner.at(header_tick(index + i + 1.5)) for i in reversed(range(8))])

    first, pid = header_byte(14), header_byte(24)
    require(first == 0x55, "LIN sync")
    header = "0" * 13 + "1"
    for value in (first, pid):
        header += "0" + f"{value:08b}"[::-1] + "1"
    expected_edges = [header_tick(i) for i, v in enumerate(header) if v != header[i - 1]]
    require(owner.edges == expected_edges, "LIN header edges")
    ident = pid & 63
    a, b, c, d, e, f = [(ident >> i) & 1 for i in range(6)]
    parity = (a ^ b ^ c ^ e) | ((1 ^ b ^ d ^ e ^ f) << 1)
    require((pid >> 6) ^ parity == int(bad), "LIN parity control")
    end = header_tick(34)
    result = dict(start_ps=brk, end_ps=end, pid=pid, reply=[])
    if bad:
        require(drive.initial == 0 and not drive.edges, "LIN answered bad parity")
        return result
    require(drive.initial == 0 and drive.edges and drive.edges[0] >= end, "LIN early or missing drive")
    starts, reply, margins = [], [], []
    edge = 0
    for _ in range(3):
        require(edge < len(drive.edges), "LIN missing byte")
        start = drive.edges[edge]
        require(0 <= start - end < 2084 * TICK, "LIN response gap")
        starts.append(start)
        bits = []
        for i in range(10):
            middle = start + round((2 * i + 1) * 6250 * TICK / 6)
            bit = wire.at(middle)
            margins.append(wire.gaps(middle))
            require(min(margins[-1]) >= 800 * TICK, "LIN bit stability")
            if bit != (bits[-1] if bits else 1):
                require(
                    edge < len(drive.edges)
                    and abs(drive.edges[edge] - start - round(i * 6250 * TICK / 3)) < 242 * TICK,
                    "LIN unexpected edge",
                )
                edge += 1
            bits.append(bit)
        require(bits[0] == 0 and bits[9] == 1, "LIN framing")
        reply.append(number(reversed(bits[1:9])))
        end = start + 10 * 2083 * TICK
    require(edge == len(drive.edges), "LIN extra drive")
    require(reply[:2] == {0x12: [0x3C, 0xA7], 0x21: [0xC0, 0x5D]}.get(ident), "LIN payload")
    carry = pid + sum(reply[:2])
    while carry > 255:
        carry = (carry & 255) + (carry >> 8)
    require(reply[2] == 255 - carry, "LIN enhanced checksum")
    result.update(
        end_ps=end,
        reply=reply,
        byte_starts_ps=starts,
        min_before_sample_ps=min(m[0] for m in margins),
        min_after_sample_ps=min(m[1] for m in margins),
    )
    return result


def smbus(rows, bad):
    scl, host, drive, sda = (Wire(rows, col, bit) for col, bit in ((1, 6), (1, 7), (3, 7), (4, 7)))
    clocks = scl.pulses(0, "SMBus SCL")
    require(len(clocks) == (19 if bad else 65), "SMBus clock count")
    require(all(b - a == 200 * TICK for a, b in clocks), "SMBus SCL low time")
    marks = [t for t in sda.edges if scl.at(t)]
    require([sda.at(t) for t in marks] == ([0, 1] if bad else [0, 0, 1]), "SMBus START and STOP")
    require([t for t in host.edges if scl.at(t)] == marks, "SMBus host START and STOP")
    require(all(not drive.at(t) for t in marks), "SMBus device drive at START or STOP")
    require(
        drive.initial == 0 and all(not scl.at(t) for t in drive.edges),
        "SMBus device changed SDA outside low phase",
    )
    handoffs = []
    for index, (a, b) in enumerate(clocks):
        require(all(t == a + 20 * TICK for t in host.between(a, b)), "SMBus host setup")
        edges = drive.between(a, b)
        if len(edges) > 1:
            # Address ACK is released and the first low data bit is driven
            # separately, while the controller holds SCL low.
            require(index == 46 and len(edges) == 2 and drive.at(b), "SMBus output glitch")
            handoffs.append(edges[1] - edges[0])
    values, margins, setup, hold = [], [], [], []
    for part, (start, stop) in enumerate(zip(marks, marks[1:])):
        rises = [b for a, b in clocks if start < a < b < stop]
        nbytes = 2 if bad else (4 if part == 0 else 3)
        require(len(rises) == 9 * nbytes + 1, "SMBus clock grouping")
        require(
            rises[0] == start + 400 * TICK and rises[-1] == stop - 200 * TICK, "SMBus boundary timing"
        )
        require(all(b - a == 400 * TICK for a, b in zip(rises, rises[1:])), "SMBus clock period")
        require(not drive.at(rises[-1]), "SMBus drive at STOP or restart")
        for index in range(nbytes):
            reading = part == 1 and index > 0
            bits = []
            for bit, edge in enumerate(rises[9 * index : 9 * (index + 1)]):
                middle = edge + 100 * TICK
                a, b = sda.gaps(middle)
                require(min(a, b) >= 100 * TICK, "SMBus SDA changed during SCL high")
                target = reading != (bit == 8)
                if target:
                    require(host.at(middle), "SMBus controller drove target bit")
                    margins.append((a, b))
                    setup.append(a - 100 * TICK)
                    hold.append(b - 100 * TICK)
                else:
                    require(not drive.at(middle), "SMBus target drove controller bit")
                bits.append(sda.at(middle))
            nack = (bad and index == 1) or (reading and index == 2)
            require(bits[8] == int(nack), "SMBus ACK decision")
            values.append(number(bits[:8]))
    require(values[0] == 0x54, "SMBus write address")
    if bad:
        require(values == [0x54, 0x91], "SMBus rejected command")
    else:
        _, command, lo, hi, read, rlo, rhi = values
        require(read == 0x55 and command in (0x90, 0x7E), "SMBus read address or command")
        expected = (lo + {0x90: 0x53, 0x7E: 0xFE}[command]) & 255
        require((rlo, rhi) == (expected, hi), "SMBus response")
    return dict(
        start_ps=marks[0],
        end_ps=marks[-1],
        bytes=values,
        command_ack=not bad,
        min_before_sample_ps=min(m[0] for m in margins),
        min_after_sample_ps=min(m[1] for m in margins),
        min_before_scl_rise_ps=min(setup),
        min_after_scl_fall_ps=min(hold),
        read_handoff_release_ps=handoffs,
    )


def decode(events, require_drive=False):
    times = [row[0] for row in events]
    require(
        times
        and times[0] == 0
        and times[-1] == BOUNDS[-1]
        and all(a < b for a, b in zip(times, times[1:])),
        "capture duration or ordering",
    )
    require(events[-1][1:] == events[-2][1:], "final marker changed levels")
    resolved = []
    for t, host, po, oe in events:
        require(all(0 <= value <= 255 for value in (host, po, oe)), "pin byte range")
        require(host & 0x1E == 0x1E and oe & 0x5E == 0x1E, "loopback or SCL ownership")
        require(po & oe & 0xA1 == 0, "driven-high bus")
        resolved.append((t, host, po, oe, host & (po | ~oe)))
    results = {}
    for i, name in enumerate(ROUNDS):
        start, end = BOUNDS[i : i + 2]
        left = bisect_right(times, start)
        rows = [(start, *resolved[left - 1][1:]), *resolved[left : bisect_left(times, end)]]
        rows.append((end, *rows[-1][1:]))
        bad = name == "malformed"
        can_result, lin_result, smb_result = can(rows, bad), lin(rows, bad), smbus(rows, bad)
        require(
            (can_result["id"], can_result["data"], lin_result["pid"], smb_result["bytes"][1:4])
            == REQUESTS[i],
            "unexpected request",
        )
        buses = (can_result, lin_result, smb_result)
        intersection = min(bus["end_ps"] for bus in buses) - max(bus["start_ps"] for bus in buses)
        require(intersection > 0, "transactions never overlapped")
        simultaneous = []
        for a, b in zip(rows, rows[1:]):
            if a[3] & 0xA1 == 0xA1:
                if simultaneous and simultaneous[-1][1] == a[0]:
                    simultaneous[-1][1] = b[0]
                else:
                    simultaneous.append([a[0], b[0]])
        total = sum(b - a for a, b in simultaneous)
        if require_drive and not bad:
            require(total > 0, "successful responses never drove low together")
        results[name] = dict(
            can=can_result,
            lin=lin_result,
            smbus=smb_result,
            transaction_overlap_ps=intersection,
            drive_overlap_ps=total,
            drive_intervals_ps=simultaneous,
        )
    return results


def check(path, require_drive=False):
    return decode(load_events(path), require_drive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--require-drive", action="store_true")
    args = parser.parse_args()
    print(json.dumps(check(args.path, args.require_drive), indent=2))
