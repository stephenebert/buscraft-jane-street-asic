# SPDX-License-Identifier: Apache-2.0
"""Replay a recorded reader clock on one RP2040 PIO state machine."""

from bisect import bisect_right
from collections import deque
from pathlib import Path

from pioemu import State, __version__, emulate

# Times are integer picoseconds. The emulator supplies the instruction behavior.
CLOCK = 8_000
WIRE = 10_000
HIGH = 200_000


def replay(rises, word):
    if __version__ != "0.88.0":
        raise ValueError("This comparison used rp2040-pio-emulator 0.88.0")
    image = Path(__file__).with_name("hx.hex")
    program = [int(s, 16) for s in image.read_text().splitlines()]
    # Remove only an integer number of idle cycles, preserving absolute phase.
    origin = (rises[0] // CLOCK - 100) * CLOCK

    def inputs(clock: int):
        t = origin + clock * CLOCK - 3 * CLOCK - WIRE
        i = bisect_right(rises, t) - 1
        return 2 if i >= 0 and t < rises[i] + HIGH else 0

    # GPIO0 carries the sample. GPIO1 supplies the clock. Preload one FIFO word.
    start = State(pin_directions=1, pin_values=1, transmit_fifo=deque([(word << 8) | 0x80]))
    states = emulate(
        program, initial_state=start, wrap_target=2, wrap_top=9,
        stop_when=lambda op, s: origin + s.clock * CLOCK > rises[-1] + 600_000,
        input_source=inputs, out_base=0, out_count=1, set_base=0, set_count=1,
        shift_osr_right=False,
    )
    outputs = []
    changes = []
    for before, after in states:
        observed = origin + before.clock * CLOCK + CLOCK + WIRE
        if before.program_counter == 6:  # OUT executes once per reader clock.
            outputs.append((observed, after.pin_values & 1))
        if (before.pin_values ^ after.pin_values) & 1:
            changes.append((observed, after.pin_values & 1))

    def read(t):
        i = bisect_right(changes, (t, 2)) - 1
        return 1 if i < 0 else changes[i][1]

    if len(outputs) != len(rises) or after.transmit_fifo:
        raise ValueError("Unexpected OUT count or unconsumed input")
    if any(read(t - 100_000) for t in rises[::25]):
        raise ValueError("Missing low ready level before a frame")
    return [(o, v, read(t + 100_000), read(t + 390_000))
            for t, (o, v) in zip(rises, outputs)]
