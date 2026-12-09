# SPDX-License-Identifier: Apache-2.0
"""Conventional Miller, 100 kbit/s, both edge directions, on pad 0.

Assemble one leading zero, x MSB first and one trailing zero. A one toggles
at mid-cell. A zero toggles at its start only after a zero, including the
assumed zero before the frame. The final level is held through idle.
"""
from .interface import dual, wave

OPTIONS = {"baudrate": 100_000, "edge": "either"}
HALF = 250
END_NS = 130_000


def cells(x):
    level = 1
    previous = 0
    for digit in f"0{x:08b}0":
        bit = int(digit)
        if previous == 0 and bit == 0:
            level ^= 1
        yield level, HALF
        level ^= bit
        yield level, HALF
        previous = bit


def emit(p, x, prefix):
    wave(p, cells(x))


def build(a, b):
    return dual(a, b, 1, 1, emit)
