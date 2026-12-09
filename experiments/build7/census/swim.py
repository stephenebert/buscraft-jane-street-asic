"""STM8 SWIM low-speed WOTF, one byte x to address 0x000120.

ST UM0470 rev. 4 sections 3.3-3.6. A 4 MHz SWIM clock gives 32 us sync
and 5.5 us bits. Precompute MSB-first fields and XOR parity. Emulate both
ends, including target sync and ACKs, by driving low or releasing. Assumes
an active, memory-enabled link. No entry sequence or actual target.
"""
from .interface import new, op, delay


END_NS = 390_000


def _low_high(p, low, high):
    p.emit(op.direction(1))
    delay(p, low - 1)
    p.emit(op.direction(0))
    delay(p, high - 1)


def _packet(p, value, width, extra=0):
    bits = [0] + [(value >> i) & 1 for i in reversed(range(width))]
    bits.extend((value.bit_count() & 1, 1))  # Parity, target ACK.
    for i, bit in enumerate(bits):
        low = 25 if bit else 250
        _low_high(p, low, 275 - low - (extra if i == len(bits) - 1 else 0))


def build(a, b):
    p = new()
    p.emit(op.wait(99), op.out(0))
    _low_high(p, 1600, 500)
    _packet(p, 2, 3)  # WOTF.
    for v in (1, 0, 1):  # Count, address extended and high bytes.
        _packet(p, v, 8)
    _packet(p, 0x20, 8, extra=1)  # Budget one cycle for the selector.
    p.branch('jpin', 'second', 3, 1)
    _packet(p, a, 8)
    p.branch('jmp', 'park')
    p.label('second')
    _packet(p, b, 8)
    p.label('park')
    p.branch('jmp', 'park')
    return p.finish().words
