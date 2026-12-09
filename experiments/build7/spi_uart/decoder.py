# SPDX-License-Identifier: Apache-2.0
"""Decode the public wires without a program image, instruction model or peer implementation."""
from bisect import bisect_right
import csv


def require(ok, label):
    if not ok:
        raise ValueError(label)


def read(path):
    with path.open() as f:
        r = csv.reader(f)
        require(next(r) == ['ns', 'host', 'drive', 'pads', 'oe'], 'header')
        rows = [(int(t), int(h, 16), int(d, 16), int(p, 16), int(o, 16)) for t, h, d, p, o in r]
    require(len(rows) > 2 and rows[0][0] == 0, 'capture')
    return rows


def events(rows, column, mask):
    return [(r[0], r[column] & mask) for prev, r in zip(rows, rows[1:])
            if (prev[column] ^ r[column]) & mask]


def levels(rows):
    times = [r[0] for r in rows]
    return lambda t, pin: (rows[bisect_right(times, t)-1][3] >> pin) & 1


def physical(rows):
    prev = -1
    for t, h, d, pads, oe in rows:
        require(t > prev and all(0 <= x <= 255 for x in (h, d, pads, oe)), 'pin record')
        require(not d & oe and not (h ^ pads) & ~oe, 'contention or input mismatch')
        prev = t


def spi(rows, late=False):
    physical(rows)
    at = levels(rows)
    require(rows[0][1:] == (0xfa, 0, 0xfa, 0) and events(rows, 4, 255) == [(30, 13)], 'SPI OE')
    require(all((h & ~2) == 0xf8 for _, h, *_ in rows), 'SPI unrelated host change')
    cs = events(rows, 3, 8)
    require(len(cs) == 2 and cs[0][1] == 0 and cs[1][1] == 8, 'SPI select')
    start, stop = cs[0][0], cs[1][0]
    require(events(rows, 2, 255) == [(start + 20, 2), (stop + 20, 0)], 'MISO ownership')
    edges = events(rows, 3, 4)
    rise = [t for t, x in edges if x]
    fall = [t for t, x in edges if not x]
    require(len(rise) in (8, 32) and len(rise) == len(fall), 'SPI clock count')
    require(start == 110 and rise[0] - start == 180 and stop - fall[-1] == 220, 'CS timing')
    require(all(b - a == 200 for a, b in zip(rise, fall)), 'SCK high')
    lows = [a - b for a, b in zip(rise[1:], fall)]
    require(all(dt == (280 if i % 8 == 0 else 200) for i, dt in enumerate(lows, 1)), 'SCK low')
    require(rows[-1][0] == (6000 if len(rise) == 8 else 16000), 'SPI capture length')
    # Every data transition must occur in a low half-cycle before sampling.
    # The single deliberately bad pulse must also be present at its exact offsets.
    wrong = []
    for pin in (0, 1):
        for t, _ in events(rows, 3, 1 << pin):
            if pin == 1 and t == stop + 20:
                continue
            if not any(a < t < b for a, b in zip([start] + fall[:-1], rise)):
                wrong.append((pin, t - rise[0]))
    require(wrong == ([(1, 60), (1, 180)] if late else []), 'SPI unstable data')
    def stream(pin, delay=0):
        return bytes(sum(at(t + delay, pin) << (7-i) for i, t in enumerate(rise[j:j+8]))
                     for j in range(0, len(rise), 8)).hex()
    return dict(tx=stream(0), peer=stream(1), high_phase_140ns=stream(1, 140),
                clocks=len(rise), cs_low_ns=stop-start, interbyte_low_ns=lows[7::8],
                unstable_miso_offsets_ns=[t for _, t in wrong])


def uart_line(rows, pin):
    at = levels(rows)
    changes = events(rows, 3, 1 << pin)
    end = 0
    starts, bad, data = [], [], []
    for t, level in changes:
        if t < end:
            require((t - starts[-1]) % 1000 == 0, 'UART non-bit edge')
            continue
        if t == end and level and bad and bad[-1] == len(starts):
            continue  # return to idle after malformed stop
        require(not level and at(t-1, pin), 'UART start')
        starts.append(t)
        end = t + 10000
        require(end <= rows[-1][0] and not at(t+500, pin), 'UART short frame')
        data.append(sum(at(t + 1500 + i*1000, pin) << i for i in range(8)))
        if not at(t+9500, pin):
            bad.append(len(starts))
    require(len(starts) == 4 and at(rows[-1][0], pin), 'UART frame count or idle')
    return bytes(data).hex(), starts, bad


def uart(rows):
    physical(rows)
    require(rows[0][1:] == (255, 16, 255, 0) and rows[-1][0] == 45000, 'UART capture')
    require(all(d == 16 and (h | 16) == 255 for _, h, d, *_ in rows), 'UART ownership')
    require(events(rows, 4, 255) == [(10, 1), (40190, 0)], 'UART TX enable')
    tx, a, errors = uart_line(rows, 0)
    peer, b, bad = uart_line(rows, 4)
    require(not errors and a == [70 + 10040*i for i in range(4)], 'UART TX timing')
    require(b == [447 + 10000*i for i in range(4)], 'UART peer timing')
    overlap = [10000 - abs(x-y) for x, y in zip(a, b)]
    require(min(overlap) > 9000 and tx != peer, 'UART duplex')
    return dict(tx=tx, peer=peer, tx_starts_ns=a, rx_starts_ns=b, bad_stops=bad,
                corresponding_frame_overlap_ns=overlap)
