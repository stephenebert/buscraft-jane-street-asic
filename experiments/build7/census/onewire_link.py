"""Normal-speed 1-Wire, 70 us slots (14.29 kbit/s). Preselect write
low times from x LSB first. One open-drain pad emits both the master
reset and synthetic slave presence. No ROM function processing or reads.
"""
from .interface import dual, delay, op

END_NS = 1_590_000


def slot(p, low_us, total_us):
    p.emit(op.direction(1))
    delay(p, 50 * low_us - 1)
    p.emit(op.direction(0))
    delay(p, 50 * (total_us - low_us) - 1)


def emit(p, x, prefix):
    delay(p, 500)
    slot(p, 500, 530)
    slot(p, 120, 470)  # First data slot starts 500 us after reset release.
    for k in range(8):
        slot(p, 6 if x >> k & 1 else 62, 70)


def build(a, b):
    return dual(a, b, 0, 0, emit)
