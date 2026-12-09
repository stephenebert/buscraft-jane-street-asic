"""TLC5620 serial write to DAC B, gain 1, code x at 1 MHz.

Precompute address and range (010), then shift x MSB first. LDAC stays
low for immediate update on LOAD. Digital transaction only, following
the falling-edge convention of libsigrokdecode tlc5620.
"""
from .interface import dual, op, delay, pulse

END_NS = 16_000


def _emit(p, x, prefix):
    delay(p, 25)
    for i, bit in enumerate((0, 1, 0)):
        pulse(p, 5 | (bit << 1), 25)
        pulse(p, 4 | (bit << 1), 23 if i == 2 else 25)
    p.emit(op.load(op.reverse_byte(x)), op.count(8))
    p.label(prefix)
    p.emit(op.set_pin(0, 1), op.shift(1), op.wait(22),
           op.set_pin(0, 0), op.wait(22))
    p.branch('loop', prefix)
    pulse(p, 5, 25)
    pulse(p, 1, 25)
    p.emit(op.out(5))


def build(a, b):
    return dual(a, b, 15, 5, _emit)
