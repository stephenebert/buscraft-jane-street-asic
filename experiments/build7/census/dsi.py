# SPDX-License-Identifier: Apache-2.0
"""DSI lighting command, 1200 baud (600 data bits/s) after 10x scaling.

Precompute x MSB first with a falling mid-bit for one, rising for zero.
Pad 0 carries one high start interval, 16 data halves and low stop/idle
for at least four intervals. Logic levels only, no ballast voltage model.
"""
from .interface import delay, dual, wave

HALF = 4167
END_NS = 2_270_000


def emit(p, x, prefix):
    delay(p, 6 * HALF)
    symbols = [(1, HALF)]
    for i in range(7, -1, -1):
        bit = (x >> i) & 1
        symbols.extend([(bit, HALF), (1 - bit, HALF)])
    symbols.append((0, 1))
    wave(p, symbols)


def build(a, b):
    return dual(a, b, 1, 0, emit)
