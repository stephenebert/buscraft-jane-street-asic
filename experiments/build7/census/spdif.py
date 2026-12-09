"""S/PDIF framing at 1 Mbit/s (15.625 kHz stereo, nonstandard test rate).

Transmit a silent W for clock recovery, a block
start B with x in the high sample byte and a silent W. Precompute BMC,
preamble runs and even parity. V/U/C are zero. No full channel-status
block. libsigrokdecode spdif measures its first width from capture start,
so start the first W after 120 ns of driven low to put that measurement
in the three-half-cell band. Its printed bitrate units are misleading.
"""
from .interface import dual, op, pulse, delay


END_NS = 100_000
HALF = 25


def _subframe(p, runs, sample):
    # A preamble and an even-parity payload both preserve the prior level.
    level = 0
    for width in runs:
        level ^= 1
        pulse(p, level, HALF * width)
    word = sample | ((sample.bit_count() & 1) << 27)
    for i in range(28):
        level ^= 1
        if (word >> i) & 1:
            pulse(p, level, HALF)
            level ^= 1
            pulse(p, level, HALF)
        else:
            pulse(p, level, 2 * HALF)


def _emit(p, x, prefix):
    delay(p, 5)  # Six clocks from direction enable to the first preamble.
    w = (3, 2, 1, 2)
    _subframe(p, w, 0)
    _subframe(p, (3, 1, 1, 3), x << 16)
    _subframe(p, w, 0)
    p.emit(op.out(1))  # Boundary edge completes the last parity bit.


def build(a, b):
    return dual(a, b, 1, 0, _emit)
