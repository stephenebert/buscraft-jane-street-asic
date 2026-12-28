# SPDX-License-Identifier: Apache-2.0
"""Post-freeze guest transport checks with a different synthetic sensor."""
from pathlib import Path
from adapter import scan


def crc8(data):
    crc = 0
    for x in data:
        crc ^= x
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8c if crc & 1 else 0)
    return crc


def bits(data):
    return [(x >> i) & 1 for x in data for i in range(8)]


def check(version, broken=False):
    # Synthetic ROM and a constant +10 C, independent from the RTL cases.
    prefix = bytes.fromhex('28 01 02 03 04 05 06')
    rom = prefix + bytes([crc8(prefix)])
    frame = bytes.fromhex('a0 00 4b 46 7f ff 0c 10')
    data = frame + bytes([crc8(frame)])
    script = []

    def transaction(mask, request, reply=()):
        script.append((mask, 'R', 0))
        script.extend((mask, str(x), x) for x in bits(request))
        script.extend((mask, '1', x) for x in reply)

    transaction(1, [0xf0])
    for x in bits(rom):
        script.extend(((1, '1', x), (1, '1', 1-x), (1, str(x), x)))

    reply = bits(data)
    if broken:
        reply[-1] ^= 1

    if version == 'old':
        for _ in range(10 if broken else 1):
            transaction(3, [0xcc, 0xb4], [1]*8)
            transaction(3, [0xcc, 0x44])
            transaction(3, [0xcc, 0xbe], reply)
    else:
        match = bytes([0x55]) + rom
        transaction(1, match + b'\xb4', [1])
        transaction(1, match + b'\xbe', bits(data))
        transaction(3, match + b'\x44')
        for _ in range(5 if broken else 1):
            transaction(3, match + b'\xbe', reply)

    def exchange(op, connected):
        mask, want, sample = script.pop(0)
        assert (mask, want) == (connected, op), (mask, want, connected, op)
        return sample

    name = version + ('-corrupt' if broken else '-valid')
    text = scan(exchange, Path(__file__).resolve().parent / 'mock' / name, version)
    assert not script, len(script)
    if broken:
        if version == 'old':
            assert ' NO\n' in text
        else:
            assert text == ''
    else:
        line = ' '.join(f'{x:02x}' for x in data)
        assert text == f'{line} : crc={crc8(frame):02x} YES\n{line} t=10000\n', text
    print(name, 'OK', repr(text), flush=True)


if __name__ == '__main__':
    for broken in (False, True):
        for version in ('old', 'new'):
            check(version, broken)
