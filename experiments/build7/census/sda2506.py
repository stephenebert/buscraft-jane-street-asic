"""SDA2506 composite read from address 0x12 at 100 kHz.

Precompute LSB-first address plus read control. Clock the selected byte x
LSB first in data mode. The same output emulates both bus participants,
without electrical turnaround. Follows libsigrokdecode sda2506.
"""
from .interface import dual, op, pulse, delay


END_NS = 185_000


def _emit(p, x, prefix):
    delay(p, 250)
    for bit in range(8):
        data = ((0x12 >> bit) & 1) << 1  # bit 7 is the read control (0).
        pulse(p, data | 4, 250)
        pulse(p, data | 5, 250)
    pulse(p, 4, 250)
    pulse(p, 0, 249)
    p.emit(op.load(x), op.out(1), op.count(8))
    p.label(prefix)
    p.emit(op.shift(1), op.wait(246), op.set_pin(0, 0),
           op.wait(248), op.set_pin(0, 1))
    p.branch('loop', prefix)
    delay(p, 250)
    p.emit(op.set_pin(2, 1))


def build(a, b):
    return dual(a, b, 7, 4, _emit)
