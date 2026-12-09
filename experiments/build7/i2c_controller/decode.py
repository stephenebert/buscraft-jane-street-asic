# SPDX-License-Identifier: Apache-2.0
"""Decode resolved transitions without access to the assembler or peer state."""
import csv
from typing import NamedTuple


class Row(NamedTuple):
    ns: int
    host: int
    drive: int
    pads: int
    oe: int
    status: int


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def parse(pins, loader):
    data = csv.reader(pins.splitlines())
    require(next(data) == list(Row._fields), 'pin header')
    rows = [Row(int(t), *(int(v, 16) for v in args)) for t, *args in data]
    data = csv.reader(loader.splitlines())
    require(next(data) == ['ns', 'request', 'uo'], 'loader header')
    return rows, [(int(t), op, int(uo, 16)) for t, op, uo in data]


# Each group starts with an address byte, and each pair is (wire byte, ninth bit).
# These vectors are deliberately independent of the program builder.
WRITE = [(0x90, 0), (0x12, 0)]
READ = [(0x91, 0), (0x96, 1)]
COMBINED = [WRITE, [(0x91, 0), (0x69, 0), (0xa3, 0), (0x5c, 1)]]
EXPECTED = {
    'write': [WRITE],
    'read': [READ],
    'combined': COMBINED,
    'stretched': COMBINED,
    'alternate': [WRITE, [(0x91, 0), (0, 0), (255, 0), (0x87, 1)]],
    'nack_address': [[(0x91, 1)]],
    'nack_data': [[(0x90, 0), (0x12, 1)]],
    'nack_restart': [WRITE, [(0x91, 1)]],
}


def decode_group(samples):
    require(samples and len(samples) % 9 == 0, 'partial byte')
    result = []
    for pos in range(0, len(samples), 9):
        data = samples[pos:pos + 9]
        from_target = pos > 0 and bool(result[0][0] & 1)
        for i, row in enumerate(data):
            # The sender must let go for the receiver's ninth clock.
            target_turn = from_target ^ (i == 8)
            require(not ((row.oe if target_turn else row.drive) & 1), 'wrong SDA owner')
        byte = sum((row.pads & 1) << (7 - i) for i, row in enumerate(data[:8]))
        result.append((byte, data[8].pads & 1))
    return result


def readback(loader, end, fault, expected):
    require(loader and all(end < t and 0 <= uo <= 255 for t, _, uo in loader)
            and all(a[0] < b[0] for a, b in zip(loader, loader[1:])), 'loader timing')
    if fault:
        require(len(loader) == 1 and loader[0][1] == 'status' and loader[0][2] >> 1 == 0x44,
                'execution fault required, no loader error')
        return []
    require(len(loader) == 3 * len(expected) + 1, 'pause count')
    values = []
    for i in range(0, len(loader) - 1, 3):
        status, lo, hi = loader[i:i + 3]
        require(status[1] == 'status' and status[2] >> 1 == 0x32 and lo[1] == 'low'
                and hi[1] == 'high' and lo[2] >> 5 == hi[2] >> 5 == 3, 'RX snapshot')
        values.append((lo[2] >> 1 & 15) | ((hi[2] >> 1 & 15) << 4))
    require(loader[-1][1] == 'status' and loader[-1][2] >> 1 == 0x21, 'final HALT')
    require(values == expected, 'RX differs from decoded data')
    return values


def check(case, rows, loader):
    fault = case.startswith('nack_')
    terminal = 4 if fault else 3
    require(rows[0] == Row(0, 255, 0, 255, 0, 1), 'initial condition')
    require(rows[-1].pads == 255 and rows[-1].status == terminal, 'bus release or status')
    starts, stops, groups, samples = [], [], [], []
    lows, highs, setups, periods, stretch = [], [], [], [], []
    last_sda = last_scl = 0
    ended = held = None
    for prev, row in zip(rows, rows[1:]):
        t = row.ns
        require(t > prev.ns and 0 <= row.drive <= 3 and 0 <= row.oe <= 3
                and row.host == 255 ^ row.drive and row.pads == row.host & ~row.oe,
                'time, pull-up or open-drain mismatch')
        if row.status != prev.status:
            require(ended is None and row.status == terminal and row.pads == 255, 'terminal status')
            ended = t
        if ended is not None:
            require(row.pads == 255, 'activity after terminal status')
        edge = row.pads ^ prev.pads
        require(edge != 3, 'SDA and SCL changed together')
        if prev.oe & 2 and not row.oe & 2 and row.drive & 2:
            held = t
        if row.drive & 2:
            require(held is not None or row.oe & 2, 'unsolicited SCL pull-down')
        if edge & 1:
            last_sda = t
            if row.pads & 2:
                require(not stops and not (row.drive | prev.drive) & 1, 'invalid bus condition')
                if starts:
                    # One SCL rise sets up Sr or STOP. It is not a tenth data clock.
                    require(samples and samples[-1].pads & 1 == prev.pads & 1, 'missing setup')
                    require(t - last_scl >= (4000 if row.pads & 1 else 4700), 'Sr/STOP setup')
                    samples.pop()
                    groups.append(decode_group(samples))
                    samples = []
                if row.pads & 1:
                    require(starts, 'STOP before START')
                    stops.append(t)
                else:
                    starts.append(t)
        if edge & 2:
            require(starts and not stops, 'SCL outside transaction')
            if row.pads & 2:
                lows.append(t - last_scl)
                setups.append(t - last_sda)
                if held is not None:
                    require(len(groups) == 1 and len(samples) == 9, 'wrong stretch location')
                    stretch.append(t - held)
                    held = None
                if samples:
                    periods.append(t - samples[-1].ns)
                samples.append(row)
            else:
                require(row.oe & 2, 'SCL falling edge must be controller-driven')
                if starts[-1] > last_scl:
                    require(t - starts[-1] >= 4000, 'START hold')
                else:
                    highs.append(t - last_scl)
            last_scl = t
        if row.pads & prev.pads & 2 and not edge:
            require(row.drive == prev.drive and row.oe == prev.oe, 'owner changed during SCL high')
    require(ended is not None and rows[-1].ns - ended >= 100, 'terminal observation')
    if case in ('nack_address', 'nack_data'):
        require(not stops and samples and 4000 <= ended - samples[-1].ns <= 6000,
                'NACK must fault on ninth high without STOP')
        groups.append(decode_group(samples))
    else:
        require(len(stops) == 1 and not samples and ended > stops[0], 'STOP before terminal status')
    require(groups == EXPECTED[case], 'decoded bytes or ACKs')
    require(stretch == ([10843] if case == 'stretched' else []) and held is None, 'stretch duration')
    require(min(lows) >= 4700 and min(highs) >= 4000 and min(setups) >= 250
            and min(periods) >= 10000, 'clock phase, period or SDA setup')
    expected = [value for group in groups if group[0][0] & 1 for value, _ in group[1:]]
    # The single write image pauses with the reset RX value.
    rx = readback(loader, rows[-1].ns, fault, expected or [0])
    return dict(wire=[' '.join(f'{v:02x}{"N" if ack else "A"}' for v, ack in g) for g in groups],
                starts_ns=starts, stop_ns=stops[0] if stops else None, terminal_ns=ended,
                terminal='fault' if fault else 'pause', rx=rx, scl_low_ns=[min(lows), max(lows)],
                scl_high_ns=[min(highs), max(highs)], min_sda_setup_ns=min(setups),
                min_rise_period_ns=min(periods), peer_only_scl_low_ns=stretch)
