"""1 MHz TCK. Precompute the TMS path from reset to Shift-DR, shift x
LSB first on TDI, update DR and return to idle. TDO is a synthetic zero
stream. No device-specific instruction or data-register behavior.
"""
from .interface import dual, op, pulse

END_NS = 23_000


def emit(p, x, prefix):
    setup = [1] * 5 + [0, 1, 0, 0]
    scan = [(0, tms) for tms in setup]
    scan += [(x >> k & 1, int(k == 7)) for k in range(8)]
    scan += [(0, 1), (0, 0), (0, 0)]
    for tdi, tms in scan:
        pins = tdi | (tms << 3)
        pulse(p, pins, 25)
        pulse(p, pins | 4, 25)
    p.emit(op.out(0))


def build(a, b):
    return dual(a, b, 15, 8, emit)
