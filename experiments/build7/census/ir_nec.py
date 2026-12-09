"""NEC demodulated active-low envelope at 40x speed, no carrier.

Precompute address 0x12, command x and their complements LSB first.
Decoded 9/4.5 ms leader, 562.4 us marks, 562.4/1688 us spaces and
a stop mark. A repeat at 108 ms supplies the next active edge for
libsigrokdecode ir_nec to close the first message.
"""
from .interface import dual, pulse

END_NS = 3_030_000


def _emit(p, x, prefix):
    pulse(p, 0, 11250)
    pulse(p, 1, 5625)
    for value in (0x12, 0xed, x, x ^ 0xff):
        for i in range(8):
            pulse(p, 0, 703)
            pulse(p, 1, 2110 if (value >> i) & 1 else 703)
    pulse(p, 0, 703)
    # Complement pairs guarantee sixteen short and sixteen long cells.
    pulse(p, 1, 135000 - 16875 - 16 * (1406 + 2813) - 703)
    pulse(p, 0, 11250)
    pulse(p, 1, 2813)
    pulse(p, 0, 703)
    pulse(p, 1, 50)


def build(a, b):
    return dual(a, b, 1, 1, _emit)
