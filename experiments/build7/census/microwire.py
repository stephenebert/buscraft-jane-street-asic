"""Microwire, 1 MHz, 93C46-style byte WRITE to address 0x12.

Frame = start, 01, seven address bits, x, all MSB first. SO held high.
Assumes writes enabled. No busy poll or memory model. Precompute header
and reverse payload for the shifter. Edges follow libsigrokdecode microwire.
"""
from .interface import dual, op, pulse, delay

END_NS = 23_000


def _emit(p, x, prefix):
    delay(p, 50)
    p.emit(op.set_pin(0, 1))
    header = (0b101 << 7) | 0x12
    for i in range(9, -1, -1):
        bit = (header >> i) & 1
        pulse(p, 9 | (bit << 2), 25)
        pulse(p, 11 | (bit << 2), 25 if i else 24)
    p.emit(op.load(op.reverse_byte(x)), op.set_pin(1, 0), op.count(8))
    p.label(prefix)
    p.emit(op.shift(2), op.wait(21), op.set_pin(1, 1),
           op.wait(23), op.set_pin(1, 0))
    p.branch('loop', prefix)
    delay(p, 25)
    p.emit(op.out(8))


def build(a, b):
    return dual(a, b, 15, 8, _emit)
