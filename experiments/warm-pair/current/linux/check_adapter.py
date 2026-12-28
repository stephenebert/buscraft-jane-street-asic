# SPDX-License-Identifier: Apache-2.0
"""Offline, post-freeze transport checks with two synthetic serial numbers."""
from pathlib import Path
from adapter import scan, _read


def frame(data):
    crc = 0
    for x in data:
        crc ^= x
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8c if crc & 1 else 0)
    return bytes(data) + bytes([crc])


def bits(data):
    return [(x >> i) & 1 for x in data for i in range(8)]


def check_raw_parser():
    # The DS2438 temperature driver normally returns a value or EIO at
    # offset zero. Exercise the parser separately with a zero-length reply.
    ident = '26-000000000001'
    for n, err, raw, expected in [(-1, 5, '', None), (0, 0, '', ''), (2, 0, '0\n', '0\n')]:
        report = (f'W1 read /sys/bus/w1/devices/{ident}/temperature\n'
                  f'W1 bytes {n} errno {err}\nW1 temperature begin\n{raw}W1 temperature end\n')
        assert _read(report, ident) == expected
    print('Host parser OK, EIO, zero bytes and ASCII zero are distinct', flush=True)


def check(before, after, bad=0, zero=False):
    # Search finds the even ID first. The two-device case places a negative
    # signed reading second in sysfs order. Inject bad CRCs for retry tests.
    roms = {i: frame([0x26, i, 0, 0, 0, 0, 0]) for i in (1, 2)}
    temps = {1: 0x0ac0, 2: -0x0380 if before == after else 0x0ac0}
    if zero:
        temps[1] = 0
    data = {i: frame([0x00, t & 255, (t >> 8) & 255, 0, 0, 0, 0, 0])
            for i, t in temps.items()}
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

    expected = {}
    for i in sorted(order):
        prefix = b'\x55' + roms[i] if len(order) == 2 else b'\xcc'
        tx(after, prefix + b'\x44')
        for attempt in range(min(bad + 1, 3)):
            answer = bits(data[i])
            if attempt < bad:
                answer[-1] ^= 1
            tx(after, prefix + b'\xb8\x00')
            tx(after, prefix + b'\xbe\x00', answer)
        expected[f'26-{i:012x}'] = None if bad == 3 else f'{temps[i]}\n'

    def exchange(op, connected):
        mask, want, sample = script.pop(0)
        assert (mask, want) == (connected, op), (mask, want, connected, op)
        return sample

    name = f'mainline-{before}-{after}-bad{bad}'
    if zero:
        name += '-zero'
    out = Path(__file__).resolve().parent / 'mock' / name
    text = scan(exchange, out, 'mainline', before, after)
    assert not script, len(script)
    assert list(text.items()) == list(expected.items()), text
    if bad == 3:
        assert 'W1 bytes -1 errno 5' in (out / 'sysfs.log').read_text()
        assert (out / '26-000000000001-temperature.errno').read_text() == '5 EIO\n'
    if zero:
        assert text == {'26-000000000001': '0\n'}
    print(name, 'OK', repr(text), flush=True)


if __name__ == '__main__':
    check_raw_parser()
    for before, after in [(1, 3), (3, 3), (2, 2), (1, 1)]:
        check(before, after)
    check(1, 1, bad=1)
    check(1, 1, bad=3)
    check(1, 1, zero=True)
