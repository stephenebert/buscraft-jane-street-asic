"""Mode 0 SPI at 1 MHz. Pre-reverse x for the LSB shifter so the single
MOSI byte goes MSB first. Active-low CS, no MISO input or response.
"""
from .interface import dual, op, delay

END_NS = 12_000


def emit(p, x, prefix):
    p.emit(op.load(op.reverse_byte(x)), op.count(8))
    delay(p, 25)
    p.emit(op.set_pin(2, 0))
    delay(p, 4)
    p.label(prefix)
    p.emit(op.shift(1))
    delay(p, 19)
    p.emit(op.set_pin(0, 1))
    delay(p, 24)
    p.emit(op.set_pin(0, 0))
    delay(p, 3)
    p.branch('loop', prefix)
    delay(p, 20)
    p.emit(op.set_pin(2, 1))


def build(a, b):
    return dual(a, b, 7, 4, emit)
