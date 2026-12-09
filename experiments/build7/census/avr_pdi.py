"""AVR PDI synchronous UART at 2.5 MHz, STCS to register 2 with data x.

Precompute even parity, emit LSB first and two stop bits per byte.
Assumes an established PDI link. No entry or collision handling. Follows
the UART sampling and opcode conventions in libsigrokdecode avr_pdi.
"""
from .interface import dual, op, pulse


END_NS = 13_000


def _emit(p, x, prefix):
    for i, byte in enumerate((0xc2, x)):
        pulse(p, 0, 10)
        pulse(p, 1, 8)
        p.emit(op.load(byte), op.count(8))
        label = prefix + str(i)
        p.label(label)
        p.emit(op.set_pin(0, 0), op.shift(1), op.wait(7),
               op.set_pin(0, 1), op.wait(7))
        p.branch('loop', label)
        for bit in (byte.bit_count() & 1, 1, 1):
            pulse(p, bit << 1, 10)
            pulse(p, (bit << 1) | 1, 10)
    p.emit(op.out(2))


def build(a, b):
    return dual(a, b, 3, 3, _emit)
