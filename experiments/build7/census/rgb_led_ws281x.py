"""One WS2812-style pixel, GRB order as in libsigrokdecode rgb_led_ws281x.

Preassemble green x, red 0x12, blue 0x34, MSB first. At 800 kbit/s the
cells alternate 62 and 63 clocks with 400/800 ns highs. Leave DIN low
for over 300 us to latch. Assumes a fresh receiver at capture start.
"""
from .interface import delay, dual, pulse

END_NS = 340_000


def _emit(p, x, prefix):
    delay(p, 150)
    for value in (x, 0x12, 0x34):
        for bit in range(7, -1, -1):
            high = 40 if value & (1 << bit) else 20
            pulse(p, 1, high)
            pulse(p, 0, 62 + (bit & 1) - high)


def build(a, b):
    return dual(a, b, 1, 0, _emit)
