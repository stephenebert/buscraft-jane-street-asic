"""One 250 kbit/s DMX512 logic packet, idle high, no RS-485 transceiver.

A 100 us break and 16 us mark precede null, x, and 0x5a. Each byte is
loaded as a literal and shifted LSB first, 8N2, with 4 us extra mark.
Timing and framing follow the supplied libsigrokdecode dmx512 decoder.
"""
from .interface import delay, dual, op, pulse

END_NS = 268_000


def _emit(p, x, prefix):
    pulse(p, 0, 5000)
    pulse(p, 1, 800)
    for i, value in enumerate((0, x, 0x5a)):
        label = prefix + str(i)
        pulse(p, 0, 198)
        p.emit(op.load(value), op.count(8))
        p.label(label)
        p.emit(op.shift(0))
        delay(p, 198)
        p.branch('loop', label)
        pulse(p, 1, 600)


def build(a, b):
    return dual(a, b, 1, 1, _emit)
