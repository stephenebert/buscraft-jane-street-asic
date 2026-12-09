"""Active-high PWM, 500 kHz, five pulses on pad 0.

Precompute high width as 20 + x % 61 clocks out of 100. The bounded
firmware loop leaves the output low after the last period.
"""
from .interface import dual, op, pulse

END_NS = 13_000


def _emit(p, x, prefix):
    high = 20 + x % 61
    p.emit(op.count(5))
    p.label(prefix)
    pulse(p, 1, high)
    pulse(p, 0, 100 - high - 1)  # LOOP takes the remaining clock.
    p.branch('loop', prefix)


def build(a, b):
    return dual(a, b, 1, 0, _emit)
