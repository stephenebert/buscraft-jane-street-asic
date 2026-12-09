# SPDX-License-Identifier: Apache-2.0
"""Fixed-width left I²S receiver and an independent TLC5620 command loop."""
from ..interface import new, op, pulse
from ..tlc5620 import _emit as dac_write


def receiver():
    p = new()
    p.emit(op.out(0), op.direction(8))
    p.label('sync')
    # WS falls on the preceding right LSB. Consume that rising clock first.
    p.emit(op.wait_pin(1, 1), op.wait_pin(1, 0), op.wait_pin(0, 1))
    for label, count in [('upper', 8), ('lower', 7)]:
        p.emit(op.count(count))
        p.label(label)
        p.emit(op.wait_pin(0, 0), op.wait_pin(0, 1))
        p.branch('jpin', 'error', 1, 1)
        p.emit(op.in_bit(2))
        p.branch('loop', label)
        if label == 'upper':
            p.emit(op.copy_rx(reverse=True))
    # At the left LSB the peer must already be selecting the right slot.
    p.emit(op.wait_pin(0, 0), op.wait_pin(0, 1))
    p.branch('jpin', 'error', 1, 0)
    p.emit(op.in_bit(2))
    pulse(p, 8, 16)
    pulse(p, 0, 3)
    for byte in ('hi', 'lo'):
        p.emit(op.count(7 if byte == 'hi' else 8))
        p.label(byte)
        p.emit(op.shift(3), op.wait(1))
        p.branch('loop', byte)
        if byte == 'hi':
            # The last high-byte cell also reloads the shifter and count.
            p.emit(op.shift(3), op.copy_rx(reverse=True), op.wait(0))
    p.emit(op.out(0))
    p.branch('jmp', 'sync')
    p.label('error')
    pulse(p, 8, 8)
    p.emit(op.out(0))
    p.branch('jmp', 'sync')
    return p.finish().words


def transmitter():
    p = new()
    p.emit(op.out(5), op.direction(15), op.wait(49))
    p.label('repeat')
    dac_write(p, 0x96, 'code')
    p.branch('jmp', 'repeat')
    return p.finish().words
