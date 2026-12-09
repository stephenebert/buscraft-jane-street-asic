# SPDX-License-Identifier: Apache-2.0
"""Bounded common-prefix event timing, using only the existing public ISA.

All delayed cases recognize the first address-0x20 INTF read identically. Once
the read address has been acknowledged, the circuit waits a fixed number of
core clocks, raises P2, and parks. It does not look for a later transaction:
the repaired driver is allowed to omit the old driver's capture/GPIO reads.
The independently observed ACK fall and actual P2 rise define placement.
"""
from experiments.robust_trigger.program import (
    EVENT, WATCHDOG_UNITS, _receive, _start,
)
from experiments.transaction_lifetime.program import _pointer
from tools.protocol_program import Assembler, direction, limit, out, set_pin, wait


def firmware(delay_clocks):
    if type(delay_clocks) is not int or not 1 <= delay_clocks <= 40000:
        raise ValueError("delay_clocks must be an integer in [1, 40000]")
    code = Assembler()
    code.emit(out(0), direction(1 << EVENT), limit(WATCHDOG_UNITS))
    _start(code, "search")
    _receive(code, 0x40, "write_address")
    _pointer(code, 0x0e)
    _start(code, "repeated_start")
    _receive(code, 0x41, "read_address")
    code.label("delay")
    remaining = delay_clocks
    while remaining:
        clocks = min(remaining, 4096)
        code.emit(wait(clocks - 1))
        remaining -= clocks
    code.emit(set_pin(EVENT, 1))
    code.label("park")
    code.branch("jmp", "park")
    return code.finish()
