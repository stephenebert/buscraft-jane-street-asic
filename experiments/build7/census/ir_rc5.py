"""Standard RC-5, active-low demodulated envelope, 25x speed.

Preassemble two starts, toggle 0, TV address 0, and x modulo 64,
MSB first. Each decoded half is 889 us. A one marks the second
half, following the supplied libsigrokdecode ir_rc5 convention.
No carrier, repeats or extended commands.
"""
from .interface import dual, pulse

END_NS = 1_030_000


def _emit(p, x, prefix):
    frame = (3 << 12) | (x & 63)
    for index in range(13, -1, -1):
        bit = (frame >> index) & 1
        pulse(p, bit, 1778)
        pulse(p, 1 - bit, 1778)
    pulse(p, 1, 50)


def build(a, b):
    return dual(a, b, 1, 1, _emit)
