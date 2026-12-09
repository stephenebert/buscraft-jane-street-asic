"""Classical CAN RX at 1 Mbit/s, ID 0x123, DLC 1, one data byte x.
Precompute CRC-15/CAN and stuff the SOF-through-CRC field, then serialize
the resolved bus including a synthetic dominant ACK. No arbitration,
peer, retransmission or differential transceiver.
"""
from .interface import dual, delay, wave

END_NS = 76_000


def msb(value, width):
    return [value >> k & 1 for k in range(width - 1, -1, -1)]


def crc15(bits):
    crc = 0
    for bit in bits:
        feedback = bit ^ (crc >> 14)
        crc = (crc << 1) & 0x7fff
        if feedback:
            crc ^= 0x4599
    return crc


def stuff(bits):
    previous, count = None, 0
    for bit in bits:
        yield bit
        count = count + 1 if bit == previous else 1
        previous = bit
        if count == 5:
            previous = bit ^ 1
            yield previous
            count = 1


def emit(p, x, prefix):
    body = [0] + msb(0x123, 11) + [0, 0, 0] + msb(1, 4) + msb(x, 8)
    frame = list(stuff(body + msb(crc15(body), 15)))
    frame += [1, 0, 1] + [1] * 7 + [1] * 3  # Delimiters, ACK, EOF, intermission.
    delay(p, 550)
    wave(p, ((bit, 50) for bit in frame))


def build(a, b):
    return dual(a, b, 1, 1, emit)
