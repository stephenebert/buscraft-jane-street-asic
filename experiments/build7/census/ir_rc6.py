"""RC-6 mode 0, demodulated active-low envelope, 20x speed.

Preassemble a 6T/2T leader, start 1, mode 000, double-width toggle 0,
address 0x12 and command x MSB first. T is 444.4 us at decoded time,
per libsigrokdecode ir_rc6 framing. No carrier or repeats.
"""
from .interface import dual, pulse

END_NS = 1_500_000
T = 1111


def _emit(p, x, prefix):
    pulse(p, 0, 6 * T)
    pulse(p, 1, 2 * T)
    frame = (1 << 20) | (0x12 << 8) | x
    for index in range(20, -1, -1):
        bit = (frame >> index) & 1
        half = 2 * T if index == 16 else T
        pulse(p, 1 - bit, half)
        pulse(p, bit, half)
    pulse(p, 1, 50)


def build(a, b):
    return dual(a, b, 1, 1, _emit)
