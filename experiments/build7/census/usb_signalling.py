"""Low-speed 1.5 Mbit/s USB DATA0, D+ pad 0 and D- pad 1.

USB 2.0 chapters 7 and 8, LS polarity as in libsigrokdecode usb_signalling.
Precompute one-byte payload x, CRC-16/USB, bit stuffing and NRZI symbols.
Use rounded bit boundaries (33/34 clocks) and two SE0 cells then J.
One isolated logic packet, without a transaction, termination or USB PHY.
"""
from .interface import delay, dual, wave

END_NS = 36_000
OPTIONS = {'signalling': 'low-speed'}
J, K, SE0 = 2, 1, 0


def _crc16(x):
    reg = 0xffff ^ x
    for _ in range(8):
        reg = (reg >> 1) ^ (0xa001 if reg & 1 else 0)
    return reg ^ 0xffff


def _symbols(x):
    check = _crc16(x)
    level = J
    ones = 0
    for value in (0x80, 0xc3, x, check & 255, check >> 8):
        for i in range(8):
            if value & (1 << i):
                ones += 1
            else:
                level ^= J | K
                ones = 0
            yield level
            if ones == 6:
                level ^= J | K
                yield level
                ones = 0
    yield SE0
    yield SE0
    yield J


def _emit(p, x, prefix):
    delay(p, 120)
    wave(p, ((symbol, (33, 34, 33)[i % 3])
             for i, symbol in enumerate(_symbols(x))))


def build(a, b):
    return dual(a, b, 3, J, _emit)
