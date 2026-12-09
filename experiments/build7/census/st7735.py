"""ST7735 four-wire write, 5 MHz within bytes, MSB first.

RAMWR plus one RGB565 pixel (x in the high byte, zero low byte) and a
delimiting NOP. Assumes an initialized display in 16-bit mode. Byte order
is prepared at assembly time. Framing follows libsigrokdecode st7735.
"""
from .interface import dual, op, delay

END_NS = 10_000


def _emit(p, x, prefix):
    delay(p, 10)
    p.emit(op.set_pin(0, 0))
    for i, (dc, byte) in enumerate(((0, 0x2c), (1, x), (1, 0), (0, 0))):
        p.emit(op.set_pin(3, dc), op.load(op.reverse_byte(byte)), op.count(8))
        bit = prefix + str(i)
        p.label(bit)
        p.emit(op.shift(2), op.wait(1), op.set_pin(1, 1),
               op.wait(3), op.set_pin(1, 0))
        p.branch('loop', bit)
    delay(p, 5)
    p.emit(op.set_pin(0, 1))


def build(a, b):
    return dual(a, b, 15, 1, _emit)
