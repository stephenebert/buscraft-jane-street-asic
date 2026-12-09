"""Demodulated Qi signal-strength packet, per libsigrokdecode qi/pd.py.

Precompute the 12-one preamble, header 01, value x and XOR checksum,
with start, eight LSB-first bits, odd parity and stop per byte. Differential
biphase at 2 kbit/s after 20x time expansion. No power transfer model.
"""
from .interface import dual, delay, wave

END_NS = 1_240_000


def _emit(p, x, prefix):
    delay(p, 3750)
    bits = [1] * 12
    for byte in (1, x, x ^ 1):
        bits += [0] + [(byte >> i) & 1 for i in range(8)]
        bits += [1 ^ (byte.bit_count() & 1), 1]
    level = 1
    halves = []
    for bit in bits:
        level ^= 1
        halves.append((level, 625))
        level ^= bit
        halves.append((level, 625))
    halves.append((level ^ 1, 1250))
    wave(p, halves)


def build(a, b):
    return dual(a, b, 1, 1, _emit)
