# SPDX-License-Identifier: Apache-2.0
"""Composite Commodore IEC final byte at 140 us/bit after 2x scaling.

Pads 0..2 carry DATA, CLK and inactive ATN. Both x literals are stored,
then a shift loop sends the selected byte LSB first. The fixed listener
handshakes include EOI and byte acceptance. No addressing or arbitration.
"""
from .interface import delay, dual, op, pulse

US = 25
END_NS = 930_000


def emit(p, x, prefix):
    pulse(p, 0b101, 30 * US)    # Talker holds CLK.
    pulse(p, 0b100, 40 * US)    # Listener holds DATA.
    pulse(p, 0b110, 30 * US)    # Ready to send.
    pulse(p, 0b111, 240 * US)   # Listener ready, EOI timeout.
    pulse(p, 0b110, 80 * US)    # Listener acknowledges EOI.
    pulse(p, 0b111, 40 * US)
    p.emit(op.load(x), op.count(8), op.set_pin(1, 0), op.wait(0))
    p.label(prefix)
    delay(p, 20 * US - 2)
    p.emit(op.shift(0))
    delay(p, 50 * US - 1)
    p.emit(op.set_pin(1, 1))
    delay(p, 70 * US - 1)
    p.emit(op.set_pin(1, 0))
    p.branch("loop", prefix)
    delay(p, 20 * US - 2)
    pulse(p, 0b101, 30 * US)    # Talker releases DATA.
    pulse(p, 0b100, 80 * US)    # Listener accepts byte.
    pulse(p, 0b101, 30 * US)
    pulse(p, 0b111, 1)


def build(a, b):
    return dual(a, b, 0b111, 0b111, emit)
