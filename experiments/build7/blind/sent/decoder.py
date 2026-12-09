# SPDX-License-Identifier: Apache-2.0
"""Decode resolved pin events without importing the transmitter or the peer."""


def crc4(payload):
    # Divide the augmented bit string 0101 || data || 0000 by x^4+x^3+x^2+1.
    dividend = (5 << 28) | (payload << 4)
    while dividend.bit_length() > 4:
        dividend ^= 0x1D << (dividend.bit_length() - 5)
    return dividend


def check(rows, seed, swapped=False):
    falls, rises, controls = [], [], []
    high = True
    for ns, host, drive, pads, oe in rows:
        if drive != 0x0E or host & 0xF1 != 0xF1 or pads & 0xFE != host & 0xFE:
            raise ValueError(f"unexpected peer or spare pin at {ns} ns")
        if oe not in (0, 1) or (pads & 1) != 1 - oe:
            raise ValueError(f"expected low drive or release at {ns} ns")
        if bool(pads & 1) != high:
            high = not high
            if high:
                rises.append(ns)
            else:
                falls.append(ns)
                controls.append((host >> 1) & 7)
    if len(falls) != 28 or len(rises) != 28 or not high:
        raise ValueError("expected three frames and one closing pulse")
    selection = [5, 6, 4, 0] if swapped else [4, 7, 5, 0]
    if controls[::9] != selection:
        raise ValueError("incorrect message or fault selection")
    errors = []

    def interval(ns, ticks):
        error = abs(ns - ticks * 3000)
        if error > 20:
            raise ValueError(f"{ns} ns outside {ticks} ticks +/- 20 ns")
        errors.append(error)

    for start, end in zip(falls, rises):
        interval(end - start, 5)

    frames = []
    first, second = seed[1:3]
    if first == second:
        second ^= 1
    if swapped:
        first, second = second, first
    for index, msb in enumerate((first, second, second)):
        pos = index * 9
        interval(falls[pos + 1] - falls[pos], 56)
        nibbles = []
        for edge in range(pos + 1, pos + 9):
            delta = falls[edge + 1] - falls[edge]
            ticks = round(delta / 3000)
            if not 12 <= ticks <= 27:
                raise ValueError(f"invalid nibble period {delta} ns")
            interval(delta, ticks)
            nibbles.append(ticks - 12)
        payload = 0
        for value in nibbles[1:7]:
            payload = (payload << 4) | value
        if nibbles[0] != 0 or payload != int.from_bytes(bytes([msb]) + seed[3:5], "big"):
            raise ValueError(f"wrong status or data on frame {index + 1}")
        received = nibbles[-1]
        expected = crc4(payload)
        if received ^ expected != int(index == 1):
            raise ValueError(f"unexpected checksum on frame {index + 1}")
        frames.append(dict(payload=f"{payload:06X}", status=nibbles[0], start_ns=falls[pos],
                           duration_ns=falls[pos + 9] - falls[pos], crc=received,
                           expected_crc=expected, accepted=received == expected))
    return dict(frames=frames, tick_ns=3000, low_pulses=len(rises), intervals=len(falls)-1,
                max_error_ns=max(errors), closing_fall_ns=falls[-1], release_ns=rises[-1])


def corrupt(rows):
    # Move the last falling and rising edges one tick together. The pulse
    # stays valid, but the last CRC becomes another legal nibble value.
    altered = list(rows)
    start = max(i for i, row in enumerate(rows) if row[4] == 1)
    for i in (start, start + 1):
        ns, *levels = rows[i]
        altered[i] = (ns + 3000, *levels)
    return altered
