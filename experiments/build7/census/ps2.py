"""12.5 kHz PS/2 device frame, x LSB first with precomputed odd parity.
The composite trace includes a 120 us host clock inhibit after the idle
gap. Its falling edge lets the decoder close the stop bit. No host command,
inhibit response or electrical contention is modeled.
"""
from .interface import dual, delay, op

END_NS = 1_160_000


def level(p, mask, cycles):
    p.emit(op.direction(mask))
    delay(p, cycles - 1)


def emit(p, x, prefix):
    bits = [0] + [x >> k & 1 for k in range(8)] + [1 ^ (x.bit_count() & 1), 1]
    delay(p, 4000)
    for bit in bits:
        data = 0 if bit else 2
        level(p, data, 1000)
        level(p, data | 1, 2000)
        level(p, data, 1000)
    delay(p, 3000)
    level(p, 1, 6000)
    p.emit(op.direction(0))


def build(a, b):
    return dual(a, b, 0, 0, emit)
