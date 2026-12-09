# SPDX-License-Identifier: Apache-2.0
"""Read only the public pin capture, with no assembler or firmware dependency."""
import csv

from ...blind.run import require


def changes(rows, mask):
    result = []
    for t, _, _, pins, oe in rows:
        state = pins & mask, oe & mask
        if not result or result[-1][1:] != state:
            result.append((t, *state))
    return result


def read_word(bits):
    value = 0
    for bit in bits:
        value = (value << 1) | bit
    return value


def audio(rows, left, right, widths):
    # Sample on rising clocks. Locate MSBs relative to observed WS falling
    # boundaries, including the final boundary after the fifth frame.
    levels = changes(rows, 7)
    edges = [(t, pins) for t, pins, _ in levels[1:] if pins & 1]
    require(len(edges) == 161 and len(levels) == 323, 'audio edge count')
    require(all((pins & 1) == (i % 2 == 0) and t == 2000 + 320 * (i - 1)
                for i, (t, pins, _) in enumerate(levels[1:], 1)), 'audio clock')
    ws = [bool(pins & 2) for _, pins in edges]
    data = [bool(pins & 4) for _, pins in edges]
    boundaries = [i for i, high in enumerate(ws) if not high and (i == 0 or ws[i - 1])]
    require(boundaries == list(range(0, 161, 32)), 'left frame boundaries')
    decisions = []
    for n, start in enumerate(boundaries[:-1]):
        width = ws.index(True, start) - start
        require(width == widths[n], 'unexpected WS width')
        sample = read_word(data[start + 1:start + 17])
        other = read_word(data[start + 17:start + 33])
        require((sample, other) == (left[n], right[n]), 'serial audio payload')
        edge = edges[start + min(width, 16)][0]
        decisions.append((edge, sample if width == 16 else None))
    return decisions


def responses(rows, decisions):
    status = [(t, level) for t, level, _ in changes(rows, 8)]
    require(status[0] == (0, 0), 'diagnostic idle')
    result = []
    for i, (decision, expected) in enumerate(decisions):
        end = decisions[i + 1][0] if i + 1 < len(decisions) else rows[-1][0]
        segment = [(t, level) for t, level in status if decision <= t < end]
        require(len(segment) >= 2, 'missing status')
        (start, high), (fall, low) = segment[:2]
        require(high == 8 and low == 0 and start - decision <= 160, 'status onset')
        if expected is None:
            require(fall - start == 160 and len(segment) == 2, 'false sample or bad error pulse')
            result.append(dict(at_ns=start, latency_ns=start - decision, error=True))
            continue
        require(fall - start == 320, 'missing valid marker')
        # One low spacer followed by 16 MSB-first cells, 80 ns each.
        data = fall + 80
        require(all(0 <= t - data <= 1280 and (t - data) % 80 == 0
                    for t, _ in segment[2:]) and segment[-1][1] == 0, 'echo timing')
        value = 0
        for i_bit in range(16):
            midpoint = data + 80 * i_bit + 40
            bit = next(level for t, level in reversed(segment) if t <= midpoint)
            value = (value << 1) | (bit >> 3)
        require(value == expected, 'echo payload')
        result.append(dict(at_ns=start, latency_ns=start - decision, echo=f'{value:04x}'))
    require(status[1][0] == result[0]['at_ns'], 'spurious initial status')
    return result


def check_dac(dac):
    require(dac[0] == (0, 0x50, 0xf0), 'initial DAC levels')
    words, bits, loads = [], [], []
    rises, falls = [], []
    old = dac[0][1]
    for t, pins, oe in dac[1:]:
        require(oe == 0xf0 and not pins & 0x80, 'DAC direction or LDAC')
        if (old ^ pins) & 0x10:
            require(pins & 0x40, 'clock during LOAD')
            if pins & 0x10:
                rises.append(t)
            else:
                falls.append(t)
                bits.append((pins >> 5) & 1)
        if (old ^ pins) & 0x40:
            require(pins & 0x10, 'LOAD while clock low')
            if pins & 0x40:
                require(t - loads[-1] == 500, 'LOAD width')
            else:
                require(len(bits) == 11 and t - falls[-1] == 1000, 'DAC frame')
                words.append(read_word(bits))
                bits = []
                loads.append(t)
        old = pins
    require(words == [0x296] * 9 and not bits and old == 0x50, 'DAC payload or count')
    require(len(falls) == len(rises) == 99, 'DAC clocks')
    require(all(r - f == 500 for r, f in zip(rises, falls)), 'CLK low width')
    require(all(b - a == (2540 if i % 11 == 0 else 1000)
                for i, (a, b) in enumerate(zip(falls, falls[1:]), 1)), 'DAC clock period')
    return loads


def decode(rows, left, right, widths):
    decisions = audio(rows, left, right, widths)
    reports = responses(rows, decisions)
    dac = changes(rows, 0xf0)
    loads = check_dac(dac)
    for reply in reports:
        if reply.get('error'):
            require(any(load - 11_000 <= reply['at_ns'] < load for load in loads),
                    'error outside DAC transfer')
    return dac, dict(ws_clocks=widths, responses=reports, dac_load_ns=loads)


def check(path, expected, left, right, widths):
    with path.open() as file:
        reader = csv.reader(file)
        require(next(reader) == ['ns', 'host', 'drive', 'pads', 'oe'], 'pin header')
        rows = [(int(t), *(int(x, 16) for x in fields)) for t, *fields in reader]
    last = -1
    peer = []
    for t, host, drive, pins, oe in rows:
        require(last < t and drive == 7 and oe == 0xf8 and 0 <= pins <= 255, 'pin record')
        require((host ^ pins) & drive == 0, 'peer contention')
        if not peer or host != peer[-1][1]:
            peer.append((t, host, drive))
        last = t
    require(peer == expected[:-1] and rows[-1][0] == expected[-1][0], 'peer history')
    dac, report = decode(rows, left, right, widths)
    return rows, dac, report


def negative_controls(rows, left, right, widths):
    def inverted(mask, begin, end):
        return [(t, h, d, pins ^ mask if begin <= t < end else pins, oe)
                for t, h, d, pins, oe in rows]

    status = changes(rows, 8)
    high = [t for t, level, _ in status if level]
    fast = next(t for t, pins, _ in changes(rows, 0xf0) if not pins & 0x10)
    # Suppress one marker, invert a DAC bit and clear the last high run
    # of the recovered sample while preserving legal serial cell timing.
    trials = {'missing_marker': inverted(8, high[0], high[0] + 320),
              'altered_dac': inverted(0x20, fast, fast + 500),
              'altered_last_echo': inverted(8, high[-1], status[-1][0])}
    if 15 in widths:
        error = next(t for t in high if 30_000 < t < 35_000)
        trials['missing_reject'] = inverted(8, error, error + 160)
    rejected = {}
    for name, mutated in trials.items():
        require(mutated != rows, 'empty mutation')
        try:
            decode(mutated, left, right, widths)
        except ValueError as exc:
            rejected[name] = str(exc)
        else:
            raise ValueError(f'accepted mutation {name}')
    return rejected
