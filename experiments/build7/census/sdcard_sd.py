"""Native SD CMD8 (SEND_IF_COND), 390625 Hz clock, host only.

Precompute argument VHS=1 with check pattern x and the MSB-first CRC7
(x^7+x^3+1). Follow the token layout in libsigrokdecode sdcard_sd/pd.py.
Eight trailing clocks, no response or initialization sequence.
"""
from .interface import dual, delay, wave

END_NS = 150_000


def _emit(p, x, prefix):
    token = (0x48 << 32) | 0x100 | x
    bits = [(token >> j) & 1 for j in reversed(range(40))]
    crc = 0
    for bit in bits:
        feedback = bit ^ (crc >> 6)
        crc = ((crc << 1) & 0x7F) ^ (9 if feedback else 0)
    bits += [(crc >> j) & 1 for j in reversed(range(7))] + [1]
    delay(p, 128)
    wave(p, ((bit | clk, 64) for bit in bits + [1] * 8 for clk in (0, 2)))


def build(a, b):
    return dual(a, b, 3, 3, _emit)
