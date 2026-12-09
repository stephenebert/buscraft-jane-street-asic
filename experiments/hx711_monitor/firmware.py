# SPDX-License-Identifier: Apache-2.0
"""Check known HX711 raw words on a second Buscraft engine at 40 MHz."""

from tools.protocol_program import (
    Assembler,
    BYTE_INSTRUCTION_SET,
    acc_load,
    direction,
    in_bit,
    out,
    rx_from_acc,
    skip_ne,
    wait,
    wait_pin,
    count,
)

CLOCK, DATA, ALARM = 0, 1, 2


def monitor_program(a128=0x123456, b32=0xE1C387):
    """Read shared SCK/DOUT; drive only ALARM. Arm before the first A/128 frame.

    A bad word pulses ALARM from the 24th falling edge comparison through
    the 25th falling edge. A 27th clock requests unsupported gain A/64 and
    holds ALARM until the engine is stopped. Intended for the Linux reader's
    2.5 us half-clock and its distinct DOUT-ready transition between frames.
    """
    p = Assembler("flex-v3", instruction_set=BYTE_INSTRUCTION_SET)
    p.emit(out(0), direction(1 << ALARM))
    for channel, word in (("a128", a128), ("b32", b32)):
        if type(word) is not int or not 0 <= word <= 0xFFFFFF:
            raise ValueError(f"{channel} must be a 24-bit unsigned raw sensor word")
        p.label(channel)
        p.emit(acc_load(0))
        for i, expected in enumerate(word.to_bytes(3, "big")):
            bit = f"{channel}_byte{i}"
            matched = f"{bit}_done"
            p.emit(count(8))
            p.label(bit)
            # The peripheral updates on the rising edge and holds into the low phase.
            p.emit(wait_pin(CLOCK, 1), wait_pin(CLOCK, 0), in_bit(DATA))
            p.branch("loop", bit)
            p.emit(skip_ne(expected))
            p.branch("jmp", matched)
            p.emit(acc_load(1))
            p.label(matched)
        p.branch("jmp", "end_word")

    p.label("end_word")
    p.emit(rx_from_acc(), skip_ne(0))
    p.branch("jmp", "select")
    p.emit(out(1 << ALARM))
    p.label("select")
    p.emit(wait_pin(CLOCK, 1), wait_pin(CLOCK, 0), out(0))

    # After pulse 25, readiness before another clock means the next word is
    # A/128. After pulse 26 it means B/32. Poll both inputs until one changes.
    # The 16-clock idle interval fits well inside a 100-clock Linux half-period.
    for tail, channel, more in (("after25", "a128", "clock26"),
                                ("after26", "b32", "unsupported")):
        p.label(tail)
        p.branch("jpin", channel, DATA, 0)
        p.branch("jpin", more, CLOCK, 1)
        p.emit(wait(15))
        p.branch("jmp", tail)
        if more == "clock26":
            p.label(more)
            p.emit(wait_pin(CLOCK, 0))
    p.label("unsupported")
    p.emit(out(1 << ALARM))
    p.branch("jmp", "unsupported")
    return p.finish()
