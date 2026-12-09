# SPDX-License-Identifier: Apache-2.0
"""ATA5577C fixed-bit-length write, 125 kHz square carrier after 10x scaling.

Assemble opcode 10, lock 0, a zero-extended x (MSB first), address 011.
Carrier loops send 24 or 56 periods per bit, with a 32-period start gap
and 12-period write gaps. Set the detector minimum to 8 per DS70005357B,
section 4.12.1. Only the reader waveform is modeled, through downlink exit.
"""
from .interface import delay, new, op

PERIOD = 40
OPTIONS = {"w_gap": 8}
END_NS = 1_772_000


def carrier(p, name, periods):
    # All bursts have even length. Pair periods for counts over one byte.
    paired = periods > 255
    p.emit(op.count(periods // 2 if paired else periods))
    p.label(name)
    if paired:
        p.emit(op.out(1), op.wait(18), op.out(0), op.wait(18))
    p.emit(op.out(1), op.wait(18), op.out(0), op.wait(17))
    p.branch("loop", name)


def gap(p, periods, control_clocks=0):
    # Suppress complete carrier periods. COUNT costs one clock.
    delay(p, periods * PERIOD - 1 - control_clocks)


def build(a, b):
    p = new()
    p.emit(op.wait(99), op.out(0), op.direction(1))
    carrier(p, "power", 384)
    gap(p, 32)
    for i, digit in enumerate("100" + "0" * 24):
        carrier(p, f"prefix{i}", 56 if digit == "1" else 24)
        gap(p, 12, control_clocks=int(i == 26))

    # Pin 3 stays an input throughout the common prefix.
    p.branch("jpin", "second", 3, 1)
    for choice, x in enumerate((a, b)):
        if choice:
            p.label("second")
        for i, digit in enumerate(f"{x:08b}011"):
            carrier(p, f"data{choice}_{i}", 56 if digit == "1" else 24)
            gap(p, 12)
        # Leave the field on for at least 72 periods after the last gap.
        carrier(p, f"exit{choice}", 72 + 32 * (8 - x.bit_count()))
        p.label(f"park{choice}")
        p.branch("jmp", f"park{choice}")
    return p.finish().words
