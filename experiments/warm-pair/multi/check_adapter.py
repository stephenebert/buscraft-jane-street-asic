# SPDX-License-Identifier: Apache-2.0
"""Offline, post-freeze transport checks with two synthetic serial numbers."""
from pathlib import Path
from adapter import scan


def frame(data):
    crc = 0
    for x in data:
        crc ^= x
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8c if crc & 1 else 0)
    return bytes(data) + bytes([crc])


def bits(data):
    return [(x >> i) & 1 for x in data for i in range(8)]


def check(version, before, after):
    # In two-device discovery the even ID is found first. Reads must instead
    # sort by sysfs name. Use identical data in the attach-after-search case.
    roms = {i: frame([0x28, i, 0, 0, 0, 0, 0]) for i in (1, 2)}
    temps = {1: 10, 2: 12 if before == after else 10}
    data = {i: frame([t*16, 0, 75, 70, 127, 255, 12, 16]) for i, t in temps.items()}
    script = []

    def tx(mask, request, response=()):
        script.append((mask, 'R', 0))
        script.extend((mask, str(x), x) for x in bits(request))
        script.extend((mask, '1', x) for x in response)

    order = [i for i in (2, 1) if i & before]
    for i in order:
        tx(before, [0xf0])
        active = list(order)
        for k, bit in enumerate(bits(roms[i])):
            values = [bits(roms[j])[k] for j in active]
            script.extend(((before, '1', min(values)), (before, '1', 1-max(values)),
                           (before, str(bit), bit)))
            active = [j for j in active if bits(roms[j])[k] == bit]
        if version == 'new':
            tx(before, b'\x55' + roms[i] + b'\xb4', [1])
            tx(before, b'\x55' + roms[i] + b'\xbe', bits(data[i]))

    expected = {}
    for i in sorted(order):
        prefix = b'\x55' + roms[i]
        if version == 'old':
            if len(order) == 1:
                prefix = b'\xcc'
            tx(after, prefix + b'\xb4', [1]*8)
        tx(after, prefix + b'\x44')
        tx(after, prefix + b'\xbe', bits(data[i]))
        row = ' '.join(f'{x:02x}' for x in data[i])
        expected[f'28-{i:012x}'] = f'{row} : crc={data[i][-1]:02x} YES\n{row} t={temps[i]*1000}\n'

    def exchange(op, connected):
        mask, want, sample = script.pop(0)
        assert (mask, want) == (connected, op), (mask, want, connected, op)
        return sample

    name = f'{version}-{before}-{after}'
    text = scan(exchange, Path(__file__).resolve().parent / 'mock' / name, version, before, after)
    assert not script, len(script)
    assert list(text.items()) == list(expected.items()), text
    print(name, 'OK', repr(text), flush=True)


if __name__ == '__main__':
    for before, after in [(3, 3), (2, 2), (1, 1), (1, 3)]:
        for version in ('old', 'new'):
            check(version, before, after)
