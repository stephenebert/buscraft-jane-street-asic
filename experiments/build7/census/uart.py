"""TX of one byte x, 8N1, LSB first. A 434-clock bit gives 115207 baud
(nominal 115200). Only x is preloaded. Idle high, no RX or flow control.
"""
from .interface import dual, op, delay, pulse

END_NS = 105_000


def emit(p, x, prefix):
    p.emit(op.load(x), op.count(8))
    delay(p, 434)
    pulse(p, 0, 434)
    p.label(prefix)
    p.emit(op.shift(0))
    delay(p, 432)
    p.branch('loop', prefix)
    pulse(p, 1, 434)


def build(a, b):
    return dual(a, b, 1, 1, emit)
