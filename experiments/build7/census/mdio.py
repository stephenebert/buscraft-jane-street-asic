"""Clause 22 MDIO write, 1 MHz MDC. Prepack 32 preamble bits, ST=01,
OP=01, PHY=1, register=4, TA=10, and data 0x00xx where xx=x. Reverse
each byte for MSB-first serialization. No PHY model or read turnaround.
"""
from .interface import dual, op, delay

END_NS = 68_000


def emit(p, x, prefix):
    header = (0b0101 << 12) | (1 << 7) | (4 << 2) | 0b10
    packet = [0xff] * 4 + [header >> 8, header & 255, 0, x]
    for i, byte in enumerate(packet):
        top = prefix + '_' + str(i)
        p.emit(op.load(op.reverse_byte(byte)), op.count(8))
        p.branch('jmp', top)
        p.label(top + '_pad')
        delay(p, 3)  # Match load, count and jump between bytes.
        p.label(top)
        p.emit(op.shift(1))
        delay(p, 19)
        p.emit(op.set_pin(0, 1))
        delay(p, 24)
        p.emit(op.set_pin(0, 0))
        p.branch('loop', top + '_pad')
    p.emit(op.direction(1))  # Release MDIO to its pull-up.


def build(a, b):
    return dual(a, b, 3, 2, emit)
