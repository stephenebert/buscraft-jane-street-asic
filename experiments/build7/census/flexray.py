"""FlexRay channel A, 5 Mbit/s, static data frame in slot 1, cycle 0.

Precompute both CRCs, payload [x, 0], byte boundaries and framing per
libsigrokdecode flexray/pd.py (FlexRay 3.0.1 constants). No cluster startup,
clock synchronization or physical bus driver.
"""
from .interface import dual, delay, wave

END_NS = 30_000
OPTIONS = {'bitrate': 5_000_000}


def _crc(bits, width, poly, state):
    top = 1 << (width - 1)
    mask = 2 * top - 1
    for bit in bits:
        feedback = bool(state & top) ^ bool(bit)
        state = ((state << 1) & mask) ^ (poly if feedback else 0)
    return state


def _bits(value, size):
    return [(value >> i) & 1 for i in reversed(range(size))]


def _emit(p, x, prefix):
    # Reserved, preamble, non-null, sync, startup, ID, length in words.
    frame = [0, 0, 1, 0, 0] + _bits(1, 11) + _bits(1, 7)
    frame += _bits(_crc(frame[3:], 11, 0x385, 0x01A), 11)
    frame += _bits(0, 6) + _bits(x, 8) + _bits(0, 8)
    frame += _bits(_crc(frame, 24, 0x5D6DCB, 0xFEDCBA), 24)
    line = [0] * 9 + [1]  # TSS, FSS
    for n in range(0, len(frame), 8):
        line += [1, 0] + frame[n:n + 8]
    line += [1, 0] + [1] * 11  # FES and idle delimiter
    delay(p, 130)
    wave(p, ((bit, 10) for bit in line))


def build(a, b):
    return dual(a, b, 1, 1, _emit)
