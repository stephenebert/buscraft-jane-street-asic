"""Two stereo frames, 1.5625 MHz SCK, 16-bit samples, 48.828125 kHz.

Left = x << 8, right = silence. Precompute MSB-first slots and the
one-bit WS advance, repeat with a frame loop. Transmit only. Follows
libsigrokdecode i2s rising-edge sampling.
"""
from .interface import dual, op, pulse


END_NS = 45_000


def _emit(p, x, prefix):
    # Initial WS transition marks the LSB before the first left sample.
    pulse(p, 0, 16)
    pulse(p, 1, 15)
    p.emit(op.count(2))
    p.label(prefix)
    for channel, sample in enumerate((x << 8, 0)):
        for i in range(15, -1, -1):
            ws = channel ^ int(i == 0)
            line = (ws << 1) | (((sample >> i) & 1) << 2)
            pulse(p, line, 16)
            pulse(p, line | 1, 15 if channel and i == 0 else 16)
    p.branch('loop', prefix)
    p.emit(op.out(0))


def build(a, b):
    return dual(a, b, 7, 0, _emit)
