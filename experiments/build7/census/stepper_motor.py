"""Step/dir at 20 ksteps/s, per libsigrokdecode stepper_motor/pd.py.

Unroll 3 + x%8 positive steps and two negative steps. Reverse while
STEP is low with 12.5 us of setup. No acceleration or motor model.
"""
from .interface import dual, pulse, delay

END_NS = 640_000


def _emit(p, x, prefix):
    delay(p, 1250)
    for _ in range(3 + x % 8):
        pulse(p, 3, 1250)
        pulse(p, 2, 1250)
    pulse(p, 0, 625)
    for _ in range(2):
        pulse(p, 1, 1250)
        pulse(p, 0, 1250)


def build(a, b):
    return dual(a, b, 3, 2, _emit)
