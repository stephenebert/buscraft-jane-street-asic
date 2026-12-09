"""AM230x composite logic trace at 4x speed, one start and reply.

At decoded time the host pulls low 1.2 ms. Each sensor bit has 50 us
low and 28/70 us high, per libsigrokdecode am230x timing. Preassemble
MSB-first bytes for (256+x)/10 % RH, 22.5 C and an 8-bit additive sum.
A single driver plays both sides, without open-drain handoff.
"""
from .interface import dual, pulse

END_NS = 1_470_000


def _emit(p, x, prefix):
    pulse(p, 0, 15000)
    pulse(p, 1, 375)
    pulse(p, 0, 1000)
    pulse(p, 1, 1000)
    data = (1, x, 0, 225)
    for value in (*data, sum(data) & 0xff):
        for bit in range(7, -1, -1):
            pulse(p, 0, 625)
            pulse(p, 1, 875 if value & (1 << bit) else 350)
    pulse(p, 0, 625)
    pulse(p, 1, 50)


def build(a, b):
    return dual(a, b, 1, 1, _emit)
