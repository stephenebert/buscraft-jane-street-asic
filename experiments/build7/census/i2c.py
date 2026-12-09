"""100 kHz I2C write to 7-bit address 0x52 with data x, MSB first.
Precompute direction masks for both bytes and both synthetic ACKs. The
outputs only pull low. No peer, clock stretching or arbitration.
"""
from .interface import dual, op, delay

END_NS = 210_000


def drive(p, low, cycles):
    p.emit(op.direction(low))
    delay(p, cycles - 1)


def emit(p, x, prefix):
    delay(p, 250)
    drive(p, 2, 250)  # START
    previous = 2
    for byte in (0x52 << 1, x):
        for bit in [byte >> k & 1 for k in range(7, -1, -1)] + [0]:
            sda = 0 if bit else 2
            drive(p, previous | 1, 25)
            drive(p, sda | 1, 225)
            drive(p, sda, 250)
            previous = sda
    drive(p, 3, 250)
    drive(p, 2, 250)
    p.emit(op.direction(0))  # STOP


def build(a, b):
    return dual(a, b, 0, 0, emit)
