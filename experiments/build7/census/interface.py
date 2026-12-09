# SPDX-License-Identifier: Apache-2.0
"""Public firmware helpers. All words pass through the Build 7 production assembler."""
from tools import protocol_program as op
from tools.hardware_profile import WIDE


def new():
    return op.Assembler(WIDE, instruction_set=op.WORD_INSTRUCTION_SET)


def delay(p, clocks):
    if not isinstance(clocks,int) or clocks < 0:
        raise ValueError('negative or noninteger delay')
    while clocks:
        n = min(4096,clocks)
        p.emit(op.wait(n-1))
        clocks -= n


def pulse(p, value, clocks):
    p.emit(op.out(value))
    delay(p, clocks-1)


def wave(p, steps):
    """Emit successive (four-bit output mask, clocks) pairs, merging adjacent levels."""
    last, duration = None, 0
    for value, clocks in steps:
        if clocks <= 0:
            raise ValueError('empty pulse')
        if last is not None and value!=last:
            pulse(p,last,duration)
            duration=0
        last=value
        duration+=clocks
    if duration:
        pulse(p,last,duration)


def dual(a,b,mask,idle,emit):
    """Select between two routines on input 3 before enabling any drivers."""
    p=new()
    p.emit(op.wait(99))
    p.branch('jpin','second',3,1)
    for index,x in enumerate((a,b)):
        if index:
            p.label('second')
        p.emit(op.out(idle),op.direction(mask))
        emit(p,x,'r'+str(index))
        p.label('park'+str(index))
        p.branch('jmp','park'+str(index))
    return p.finish().words
