"""DALI forward frame, following libsigrokdecode dali/pd.py.

Broadcast direct arc power (FE, x), including the mask value FF. Assemble
MSB-first Manchester halves at 416.6 us each after 10x time expansion,
then hold high for at least two bit times. No ballast or analog interface.
"""
from .interface import dual, delay, wave

END_NS = 1_700_000


def _emit(p, x, prefix):
    delay(p, 3000)
    frame = 0x1FE00 | x
    bits = [(frame >> i) & 1 for i in reversed(range(17))]
    wave(p, ((level, 2083) for bit in bits for level in (1 - bit, bit)))
    wave(p, [(1, 8332)])


def build(a, b):
    return dual(a, b, 1, 1, _emit)
