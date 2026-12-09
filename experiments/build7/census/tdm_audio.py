"""Two 8-channel frames, 16 bits/slot, 3.125 MHz clock (24.4140625 kHz).

First channel = x << 8, others silent. Frame sync marks the preceding
LSB. Prepare the first byte MSB first and use loops for zero padding.
Transmit only. Framing based on libsigrokdecode tdm_audio.
"""
from .interface import dual, op, pulse


END_NS = 86_000


def _emit(p, x, prefix):
    pulse(p, 2, 8)
    pulse(p, 3, 8)
    for frame in range(2):
        for i in range(7, -1, -1):
            data = ((x >> i) & 1) << 2
            pulse(p, data, 8)
            pulse(p, data | 1, 8 if i else 7)
        p.emit(op.count(119))
        label = prefix + str(frame)
        p.label(label)
        pulse(p, 0, 8)
        pulse(p, 1, 7)
        p.branch('loop', label)
        sync = 2 if frame == 0 else 0
        pulse(p, sync, 8)
        pulse(p, sync | 1, 8)
    p.emit(op.out(0))


def build(a, b):
    return dual(a, b, 7, 0, _emit)
