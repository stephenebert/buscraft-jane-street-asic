"""Maple packet, 2 Mbit/s. Model the digital alternating falling strobes
from libsigrokdecode maple_bus/pd.py, including start, end and byte XOR.
Precompute source 00, destination 20, command 09 and one word [x,0,0,0].
The word is synthetic test data. No recipient or device behavior.
"""
from .interface import dual, delay, pulse, op

END_NS = 46_000


def _pair(p, first, second, loop_cost=0):
    # A falling samples B, then B falling samples A.
    pulse(p, 1 | (first << 1), 12)
    pulse(p, first << 1, 13)
    pulse(p, 2 | second, 12)
    pulse(p, second, 13 - loop_cost)


def _byte(p, value):
    for i in (6, 4, 2, 0):
        _pair(p, (value >> (i + 1)) & 1, (value >> i) & 1)


def _emit(p, x, prefix):
    delay(p, 100)
    pulse(p, 2, 13)
    for _ in range(4):
        pulse(p, 0, 12)
        pulse(p, 2, 13)
    pulse(p, 3, 12)
    checksum = 0
    p.emit(op.count(12))
    for byte in (1, 0, 0x20, 9, x):
        _byte(p, byte)
        checksum ^= byte
    p.label(prefix)
    _pair(p, 0, 0, 1)  # Remaining three bytes are zero.
    p.branch('loop', prefix)
    _byte(p, checksum)
    # Hold B low over two successive falling A edges.
    for v in (1, 0, 1, 0, 1, 3):
        pulse(p, v, 13)


def build(a, b):
    return dual(a, b, 3, 3, _emit)
