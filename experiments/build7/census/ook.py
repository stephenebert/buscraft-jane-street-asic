"""Digital OOK envelope at 50 kbit/s. Follow libsigrokdecode ook/pd.py
Manchester 1111 convention, active-low envelope, low-high = 1, high-low = 0. Assemble eight
ones, a zero delimiter, x MSB first, a terminal one and sustained idle high.
No carrier or RF model.
"""
from .interface import dual, wave, delay

END_NS = 495_000
OPTIONS = {'invert': 'yes', 'decodeas': 'Manchester', 'preamble': '1111'}


def _emit(p, x, prefix):
    delay(p, 3500)
    bits = [1] * 8 + [0] + [(x >> i) & 1 for i in reversed(range(8))] + [1]
    wave(p, ((v, 500) for bit in bits for v in (1 - bit, bit)))


def build(a, b):
    return dual(a, b, 1, 1, _emit)
