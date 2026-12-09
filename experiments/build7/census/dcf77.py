"""Unscored DCF77 time code. One nominal second in 500 clocks (10 µs).

Fixed Sunday, 6 December 2026, CET, 14:xx. Two preassembled minute choices.
This tests field order, three even-parity groups and the minute marker
on a time-expanded logic trace. No long-term stability or RF result.
"""

from .interface import dual, wave, delay

END_NS = 640_000
SCALE = 100_000


def bcd(n, width):
    return [int(b) for b in format(int(str(n), 16), f"0{width}b")[::-1]]


def even(bits):
    return bits + [sum(bits) % 2]


def emit(p, minute, prefix):
    fields = [0] * 18 + [1, 0, 1] + even(bcd(minute, 7)) + even(bcd(14, 6))
    fields += even(bcd(6, 6) + bcd(7, 3) + bcd(12, 5) + bcd(26, 8))
    delay(p, 300)
    # Prior second 58, skip 59, then transmit the complete new minute.
    wave(
        p,
        [(1, 50), (0, 950)]
        + [
            (level, duration)
            for bit in fields
            for level, duration in [(1, 50 + 50 * bit), (0, 450 - 50 * bit)]
        ],
    )


def build(a, b):
    return dual(a % 60, b % 60, 1, 0, emit)
