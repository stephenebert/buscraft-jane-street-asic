"""EM4100 Manchester ID 5A5A5A5Axx at RF/64, 125 kHz after 20x scaling.

Precompute even row and column parity for ten nibbles followed by a zero
stop bit. The controller transmits the same 64-bit tag twice. Digital
envelope only. Reference framing from libsigrokdecode em4100/pd.py.
"""
from .interface import dual, delay, wave, op

END_NS = 3_330_000


def _nibble(n):
    return [(n >> i) & 1 for i in (3, 2, 1, 0)]


def _emit(p, x, prefix):
    bits = [1] * 9
    columns = 0
    for n in [5, 10] * 4 + [x >> 4, x & 15]:
        bits += _nibble(n) + [n.bit_count() & 1]
        columns ^= n
    bits += _nibble(columns) + [0]
    delay(p, 1400)
    p.emit(op.count(2))
    p.label(prefix)
    levels = [v for bit in bits for v in (bit, 1 - bit)]
    wave(p, ((v, 640) for v in levels[:-1]))
    p.emit(op.out(levels[-1]))
    delay(p, 638)  # Include loop instruction in the last half-bit.
    p.branch('loop', prefix)
    p.emit(op.out(0))  # Close the final stop symbol.


def build(a, b):
    return dual(a, b, 1, 1, _emit)
