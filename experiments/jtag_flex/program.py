#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Resident, host-directed JTAG controller using flex-v3's existing ISA."""
from tools.protocol_program import Assembler, direction, halt, in_bit, limit, out, pause, set_pin, shift, wait

TCK, TMS, TDI, TDO = range(4)


def program(sample_pin=TDO):
    """Return three reusable entry points; host writes TX/count/PC while paused.

    `tms` clocks 1..8 LSB-first TMS bits. `data` clocks 1..8 TDI bits
    with TMS unchanged. `last` clocks one final TDI bit with TMS high.
    Every routine pauses with TCK low. TDO is sampled after the rising
    edge, inside its stable high phase, allowing the input synchronizer
    time to settle. The host must select a valid TAP path and count.
    """
    p = Assembler("flex-v3")
    p.emit(out(2), direction(7), limit(0), pause(), halt())
    p.label("tms")
    p.emit(shift(TMS), wait(2), set_pin(TCK, 1), wait(2),
           set_pin(TCK, 0), wait(2))
    p.branch("loop", "tms")
    p.emit(pause(), halt())
    p.label("data")
    p.emit(shift(TDI), wait(2), set_pin(TCK, 1), wait(2),
           in_bit(sample_pin, right=True), set_pin(TCK, 0), wait(2))
    p.branch("loop", "data")
    p.emit(pause(), halt())
    p.label("last")
    p.emit(set_pin(TMS, 1), shift(TDI), wait(2), set_pin(TCK, 1),
           wait(2), in_bit(sample_pin, right=True), set_pin(TCK, 0),
           wait(2), pause(), halt())
    return p.finish()
