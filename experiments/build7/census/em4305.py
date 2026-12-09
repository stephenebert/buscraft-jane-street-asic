"""EM4305 write-word command to user word 10, digital RF waveform only.

Per EM Microelectronic 4205-4305-DS-01 rev 5, pp. 9-10 (Tables 10-12),
use 125 kHz after 10x time expansion. A one is 32 field periods and a
zero is 18 on, 18 off. Assemble even address, command, row and column
parity. D0..7 carry x LSB first. A reversed copy in D16..23 also displays
x in libsigrokdecode em4305/pd.py's MSB-first byte annotations. The 7E
spacers bound consecutive ones. No tag, programming or response modeled.

https://www.emmicroelectronic.com/sites/default/files/products/datasheets/4205-4305-DS.pdf
"""
from .interface import new, op, delay

END_NS = 1_980_000


def _row(value, width):
    return [(value >> i) & 1 for i in range(width)] + [value.bit_count() & 1]


def _data(x):
    mirrored = op.reverse_byte(x)
    bits = []
    for byte in (x, 0x7E, mirrored, 0x7E):
        bits += _row(byte, 8)
    return bits + _row(x ^ mirrored, 8)[:-1] + [0]


def _carrier(p, periods):
    while periods:
        n = min(periods, 255)
        label = 'rf' + str(len(p.words))
        p.emit(op.count(n))
        p.label(label)
        p.emit(op.out(1), op.wait(18), op.out(0), op.wait(17))
        p.branch('loop', label)
        periods -= n


def _send(p, bits):
    # Coalesce ones with the next zero's active interval. Each gap lasts
    # 18 periods less the cycle consumed by the next counter load.
    run = 0
    for bit in bits:
        if bit:
            run += 32
        else:
            _carrier(p, run + 18)
            delay(p, 18 * 40 - 1)
            run = 0
    assert run == 0


def build(a, b):
    p = new()
    p.emit(op.wait(99), op.in_bit(3), op.out(0), op.direction(1))
    delay(p, 55 * 40)
    # Leading zero, write opcode with parity, 4-bit address and two
    # reserved zeros with parity. Address 10 ends on a field stop.
    _send(p, [0] + _row(2, 3) + _row(10, 6))
    if a != b:
        p.emit(op.skip_ne(0))
        p.branch('jmp', 'first')
        _send(p, _data(b))
        p.branch('jmp', 'end')
        p.label('first')
    _send(p, _data(a))
    p.label('end')
    _carrier(p, 320)  # Ungapped carrier signifies write mode exit.
    p.label('park')
    p.branch('jmp', 'park')
    return p.finish().words
