# SPDX-License-Identifier: Apache-2.0
"""Generate the Build 6 16 Mbaud 8N1 images. The 40 MHz clock stays fixed."""
from tools.protocol_program import (Assembler, direction, halt, in_bit, limit, load,
                                    out, pause, shift, trap, wait, wait_pin)

VECTORS = (0x00, 0xff, 0x55, 0xaa, 0x81, 0x7e)
SAMPLES = (3, 6, 8, 11, 13, 16, 18, 21, 23)
PROFILE = 'flex-quad-512'


def receiver():
    """Sample numbered clocks after first observing a low start bit."""
    asm = Assembler(PROFILE)
    asm.emit(direction(0), limit(64), wait_pin(0, 1), wait_pin(0, 0))
    previous = 0
    for tick in SAMPLES:
        asm.emit(wait(tick - previous - 2))
        if tick == SAMPLES[-1]:
            asm.branch('jpin', 'stop_ok', 0, 1)
        else:
            asm.emit(in_bit(0, right=True))
        previous = tick
    asm.emit(trap())
    asm.label('stop_ok')
    asm.emit(pause(), halt())
    return asm.finish().words


def transmitter(values):
    """Alternate 2 and 3 clocks per bit, with 25 clocks between starts."""
    values = tuple(values)
    if not 1 <= len(values) <= 24 or any(type(b) is not int or not 0 <= b <= 255 for b in values):
        raise ValueError("expected 1 to 24 bytes")
    asm = Assembler(PROFILE)
    asm.emit(direction(1))
    for index, value in enumerate(values):
        asm.emit(load(value))
        for bit, operation in enumerate([out(0)] + [shift(0)] * 8 + [out(1)]):
            clocks = 2 + bit % 2
            if bit == 9 and index + 1 < len(values):
                clocks -= 1  # The next byte's LOAD uses the final stop clock.
            asm.emit(operation, wait(clocks - 2))
    asm.emit(halt())
    return asm.finish().words
