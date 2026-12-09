# SPDX-License-Identifier: Apache-2.0
"""Synchronized, preassembled wide outputs. Engine 1 observes engine 0 on pad 0."""
from ..interface import delay, new, op, pulse


def pair(mask, idle):
    data, control = new(), new()
    # Engine 1 runs first. Pad 0 is pulled high until engine 0 drives its
    # initial zero. The synchronized WAIT consumes three clocks after that edge.
    control.emit(op.out(idle), op.direction(mask), op.wait_pin(3, 0))
    delay(control, 97)
    data.emit(op.out(0), op.direction(15))
    delay(data, 100)
    return data, control


def finish(*programs):
    for p in programs:
        p.label('idle')
        p.branch('jmp', 'idle')
    return tuple(p.finish().words for p in programs)


def aud():
    data, control = pair(3, 2)
    for opcode, value, nibbles in ((11, 0x123456a5, 8), (9, 0x3c, 2), (3, 0, 0)):
        for i in range(nibbles + 1):
            nibble = opcode if i == 0 else (value >> (4 * (i - 1))) & 15
            pulse(data, nibble, 20)
            sync = 2 if i == 0 else 0
            pulse(control, sync, 10)
            pulse(control, sync | 1, 10)
    control.emit(op.out(2))
    return finish(data, control)


def lpc():
    data, control = pair(3, 2)
    for value in (0xa5, 0x3c):
        # START, I/O read, address, TAR, ready, data, TAR. On the second
        # turnaround clock only passive pulls set the LAD level.
        fields = (0, 0, 0, 3, 15, 8, 15, None, 0, value & 15, value >> 4, 15, None)
        for index, field in enumerate(fields):
            if field is None:
                data.emit(op.direction(0))
                delay(data, 19)
            elif index == 8:
                data.emit(op.out(field), op.direction(15))
                delay(data, 18)
            else:
                pulse(data, field, 20)
            if index == 0:
                pulse(control, 0, 10)
                pulse(control, 1, 2)
                pulse(control, 3, 8)  # Release LFRAME# in the START high phase.
            else:
                pulse(control, 2, 10)
                pulse(control, 3, 10)
        pulse(control, 2, 10)
        pulse(control, 3, 10)
        data.emit(op.out(15), op.direction(15))
        delay(data, 18)
    control.emit(op.out(2))
    return finish(data, control)


def seven_segment():
    data, control = pair(7, 0)
    for mask in (0x5b, 0x6d, 0):  # common cathode digits 2, 5 and blank
        pulse(data, mask & 15, 100)
        pulse(control, mask >> 4, 100)
    return finish(data, control)
