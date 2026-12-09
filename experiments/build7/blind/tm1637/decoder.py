# SPDX-License-Identifier: Apache-2.0
"""Decode TM1637 transactions and the independent local observation port."""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(rows, seed):
    a, b = seed[1], seed[2]
    expected = [[0x44], [0xC0, a], [0x42], [0xC0, b if b != a else b ^ 1],
                [0xC0, a ^ 255]]
    frames, strobes, enables, releases = [], [], [], []
    active = None
    rises = []
    require(rows[0][3:] == rows[-1][3:] == (0xF3, 0x0C), "idle levels")
    for prev, row in zip(rows, rows[1:]):
        t, host, drive, pins, oe = row
        old, prior_oe = prev[3:]
        require(oe in (12, 14) and not (oe & drive), "unexpected ownership")
        require(not (oe & pins & 2), "DIO driven high")
        require(not ((host ^ pins) & ~oe), "unowned pin changed")
        if (oe ^ prior_oe) & 2:
            (enables if oe & 2 else releases).append(t)
        # A DIO edge with CLK continuously high delimits a transaction.
        if (pins & old & 1) and (pins ^ old) & 2:
            if pins & 2:
                require(active is not None, "unpaired STOP")
                frames.append((active, t, rises))
                active = None
            else:
                require(active is None, "unpaired START")
                active, rises = t, []
        if (pins & ~old) & 1:
            require(active is not None, "clock outside transaction")
            rises.append(row)
        if (pins & ~old) & 8:
            require(active is None, "diagnostic before STOP")
            strobes.append((t, (pins >> 2) & 1))
        if (old & 8) and ((pins ^ old) & 4):
            raise ValueError("diagnostic changed while strobed")

    require(active is None and len(frames) == len(expected), "transaction count")
    require(len(enables) == len(releases) == 7, "expected seven DIO drive pulses")
    ack_on, ack_off, segments, wire_bytes = [], [], [], []
    for i, (start, stop, rises) in enumerate(frames):
        # The last CLK rise is preparation for STOP, not a data bit.
        require(len(rises) == 9 * len(expected[i]) + 1, "clock count")
        require(all(r[0] == start + 10_000 * (k + 1) for k, r in enumerate(rises)),
                "expected 100 kHz")
        require(stop - rises[-1][0] == 5_000 and not (rises[-1][3] & 2), "STOP setup")
        packet = []
        for j in range(0, len(rises) - 1, 9):
            octet = sum(((r[3] >> 1) & 1) << k for k, r in enumerate(rises[j:j+8]))
            packet.append(octet)
            t, _, drive, pins, oe = rises[j + 8]
            require(not (drive & 2), "controller held DIO through ACK")
            if octet == 0x42 and j == 0:
                require(not (oe & 2) and pins & 2, "unsupported command acknowledged")
                continue
            require(oe & 2 and not (pins & 2), "missing ACK on ninth rising edge")
            k = len(ack_on)
            # Clock low for 5 us either side of the ninth high phase.
            on = enables[k] - (t - 5_000)
            off = releases[k] - (t + 5_000)
            require(0 <= on < 5_000 and 0 <= off < 1_000, "ACK outside turnaround")
            ack_on.append(on)
            ack_off.append(off)
        wire_bytes.append(packet)
        require(packet == expected[i], "wire payload")
        end = frames[i + 1][0] if i + 1 < len(frames) else rows[-1][0]
        diagnostic = [bit for t, bit in strobes if stop < t < end]
        if packet[0] == 0xC0:
            require(len(diagnostic) == 8, "diagnostic length")
            value = sum(bit << k for k, bit in enumerate(diagnostic))
            require(value == packet[1], "diagnostic differs from segment byte")
            segments.append(value)
        else:
            require(not diagnostic, "unexpected diagnostic")
    require(len(strobes) == 24, "unexpected diagnostic clocks")
    return dict(transactions=len(frames), wire_bytes=wire_bytes, segment_bytes=segments,
                clock_hz=100_000, ack_count=len(enables), nack_count=1,
                ack_after_fall_8_ns=ack_on, release_after_fall_9_ns=ack_off)


def corrupt(rows):
    """Release DIO throughout the first ACK pulse, including the ninth sample."""
    changed = list(rows)
    for i, (t, host, drive, pins, oe) in enumerate(rows):
        if oe & 2:
            changed[i] = (t, host, drive, pins | 2, oe & ~2)
        elif rows[i-1][4] & 2:
            break
    return changed
