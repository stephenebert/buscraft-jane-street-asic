"""PT2262-style code word, inverted logic envelope at 20x speed.

Preassemble x MSB first on A0..A7, then binary 1010 on A8..A11.
Each trit uses two 1:3 or 3:1 mark/space pairs and sync uses 1:31,
with 300 us decoded units. Mark is low, space high. The supplied
libsigrokdecode rc_encode uses width ratios regardless of polarity.
A single code word is shown, without RF or repeated code words.
"""
from .interface import dual, pulse

END_NS = 1_940_000
UNIT = 750


def _emit(p, x, prefix):
    frame = (x << 4) | 0xa
    for i in range(11, -1, -1):
        mark = 3 if frame & (1 << i) else 1
        for _ in range(2):
            pulse(p, 0, mark * UNIT)
            pulse(p, 1, (4 - mark) * UNIT)
    pulse(p, 0, UNIT)
    pulse(p, 1, 31 * UNIT)


def build(a, b):
    return dual(a, b, 1, 1, _emit)
