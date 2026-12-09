"""Wiegand 26, facility 0x12 and 16-bit ID 0x00xx (xx = x). Precompute
even then odd half-parity and serialize MSB first. Open-drain D0/D1.
At 10x decoder time expansion pulses are 50 us wide, 1 ms apart (5 us
and 100 us on the simulated pads). No reader, retries or credential logic.
"""
from .interface import dual, delay, op

OPTIONS = {'bitwidth_ms': 2}
END_NS = 2_730_000


def emit(p, x, prefix):
    payload = (0x12 << 16) | x
    even = (payload >> 12).bit_count() & 1
    odd = 1 ^ ((payload & 0xfff).bit_count() & 1)
    frame = (even << 25) | (payload << 1) | odd
    delay(p, 500)
    for k in range(25, -1, -1):
        p.emit(op.direction(1 << (frame >> k & 1)))
        delay(p, 249)
        p.emit(op.direction(0))
        delay(p, 4749)


def build(a, b):
    return dual(a, b, 0, 0, emit)
