"""SWD composite 1 MHz DP SELECT write with zero-extended x, LSB first.
Precompute request and data parity, model one clock of turnaround each
way and synthesize target OK. Assumes an already synchronized port. No
line initialization, register semantics, live target or retry path.
"""
from .interface import dual, delay, op, pulse

END_NS = 58_000


def host(p, bit, following_zeroes=0):
    pulse(p, bit << 1, 25)
    pulse(p, (bit << 1) | 1, 24 if following_zeroes else 25)
    if following_zeroes:
        p.emit(op.count(following_zeroes))


def zeroes(p, label):
    p.label(label)
    pulse(p, 0, 25)
    pulse(p, 1, 24)
    p.branch('loop', label)


def emit(p, x, prefix):
    # Start, DP, write, A2, A3, even parity, stop, park.
    for bit in (1, 0, 0, 0, 1, 1, 0, 1):
        host(p, bit)

    # End park and release SWDIO. The target starts driving after
    # the next rising edge. ACK bits stay valid across each falling
    # edge and the following rising edge.
    p.emit(op.out(2), op.direction(1))
    delay(p, 23)
    pulse(p, 3, 5)
    p.emit(op.direction(3))
    delay(p, 19)
    pulse(p, 2, 25)
    pulse(p, 3, 5)
    pulse(p, 1, 20)
    host(p, 0)
    host(p, 0)
    p.emit(op.out(0), op.direction(1))
    delay(p, 23)
    pulse(p, 1, 25)

    # Reclaim the wire with clock low. Setup remains 23 clocks.
    p.emit(op.out((x & 1) << 1), op.direction(3))
    delay(p, 23)
    pulse(p, ((x & 1) << 1) | 1, 25)
    for k in range(1, 8):
        host(p, x >> k & 1, 24 if k == 7 else 0)
    zeroes(p, prefix + '_upper')
    host(p, x.bit_count() & 1, 8)
    zeroes(p, prefix + '_idle')
    p.emit(op.out(0))


def build(a, b):
    return dual(a, b, 3, 2, emit)
