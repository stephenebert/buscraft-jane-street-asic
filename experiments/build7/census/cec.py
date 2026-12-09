"""CEC at 40x speed, Playback 1 to broadcast, three blocks.

HDMI 1.4, p. CEC-85 permits broadcast Vendor Remote Button Down (0x8a).
Preassemble 4f:8a:x with MSB-first vendor key x, EOM on the last block
and released broadcast ACK slots. Use 2.4 ms decoded bit periods as in
libsigrokdecode cec. Single message, no arbitration, peer or key release.
"""
from .interface import delay, dual, op

END_NS = 2_020_000


def _interval(p, low, total):
    # OUT stays zero. Enable to sink the line, disable to let it rise.
    p.emit(op.direction(1))
    delay(p, low - 1)
    p.emit(op.direction(0))
    delay(p, total - low - 1)


def _emit(p, x, prefix):
    _interval(p, 4625, 5625)  # 3.7 ms low, 4.5 ms overall
    for i, value in enumerate((0x4f, 0x8a, x)):
        block = (value << 2) | (int(i == 2) << 1) | 1
        for index in range(9, -1, -1):
            _interval(p, 750 if block & (1 << index) else 1875, 3000)


def build(a, b):
    return dual(a, b, 0, 0, _emit)
