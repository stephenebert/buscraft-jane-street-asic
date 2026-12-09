# SPDX-License-Identifier: Apache-2.0
"""Candidate byte-0/1 trigger with controller-NACK transaction termination.

This separate compiler preserves the original robust-trigger program. It uses
the same public ISA, START recognizer, address receivers and watchdog. A byte-1
recipe must observe an ACK after byte 0 before counting the selected byte's
edges. Arbitrary mid-byte abort recovery remains outside this bounded recipe.
"""

from experiments.robust_trigger.program import (
    EVENT, SDA, SCL, WATCHDOG_UNITS, _integer, _receive, _start,
)
from tools.protocol_program import (
    Assembler, count, direction, in_bit, limit, out, set_pin, skip_ne, wait_pin,
)


def _pointer(p, value):
    """Receive a pointer after a successfully matched write-address byte.

    That predecessor leaves RX == address << 1, hence RX bit 0 == 0.
    After seven left-shift INBITs, RX == (old_RX_bit0 << 7) | low_seven_bits.
    We check the first pointer bit directly, then compare RX with value & 127.
    Omitting that first INBIT is sound only with this known predecessor.
    """
    p.emit(wait_pin(SCL, 1))
    if value & 128:
        p.branch("jpin", "search", SDA, 0)
        p.emit(wait_pin(SCL, 0))
    else:
        p.branch("jpin", "search", SDA, 1)
        # A zero first bit can instead be the beginning of STOP. Preserve
        # the original two-wire high-phase monitor and its second SCL check.
        p.label("pointer_first_zero")
        p.branch("jpin", "pointer_tail", SCL, 0)
        p.branch("jpin", "pointer_first_zero", SDA, 0)
        p.branch("jpin", "pointer_tail", SCL, 0)
        p.branch("jmp", "search")
    p.label("pointer_tail")
    p.emit(count(7))
    p.label("pointer_bit")
    p.emit(wait_pin(SCL, 1), in_bit(SDA), wait_pin(SCL, 0))
    p.branch("loop", "pointer_bit")
    p.emit(skip_ne(value & 127))
    p.branch("jmp", "pointer_matched")
    p.branch("jmp", "search")
    p.label("pointer_matched")
    p.emit(wait_pin(SCL, 1))
    p.branch("jpin", "search", SDA, 1)
    # No final WAIT SCL=0 is needed here: the immediately following full
    # _start begins with WAIT SDA=1. A valid ACK holds SDA low during SCL
    # high, so that wait cannot consume the ACK as a START. Its subsequent
    # SDA-fall/SCL checks still distinguish a real START from data or STOP.


def firmware(recipe):
    """Compile only data_byte 0 or 1; fit 64 words without changing the ISA.

    Pointer MSB 0 uses 57/64 words for byte 0/1; MSB 1 uses 54/61 words.
    Other byte indices are explicitly unsupported by this new compiler.
    """
    if not isinstance(recipe, dict):
        raise ValueError("recipe must be a dictionary")
    allowed = {"id", "address", "pointer", "data_byte", "fall_in_byte",
               "output_pin", "output_level"}
    if set(recipe) - allowed:
        raise ValueError("unknown recipe fields")
    address = _integer(recipe.get("address"), 0, 127, "address")
    pointer = _integer(recipe.get("pointer"), 0, 255, "pointer")
    data_byte = _integer(recipe.get("data_byte"), 0, 1, "data_byte")
    bit = _integer(recipe.get("fall_in_byte"), 1, 8, "fall_in_byte")
    if recipe.get("output_pin") != EVENT or type(recipe.get("output_pin")) is not int:
        raise ValueError("this bounded recipe drives only output pin 2")
    if recipe.get("output_level") != 1 or type(recipe.get("output_level")) is not int:
        raise ValueError("this bounded recipe emits only a rising output event")

    p = Assembler()
    p.emit(out(0), direction(1 << EVENT), limit(WATCHDOG_UNITS))
    _start(p, "search")
    _receive(p, address << 1, "write_address")
    _pointer(p, pointer)
    _start(p, "repeated_start")
    _receive(p, (address << 1) | 1, "read_address")
    if data_byte == 1:
        p.emit(count(8))
        p.label("first_data_clock")
        p.emit(wait_pin(SCL, 1), wait_pin(SCL, 0))
        p.branch("loop", "first_data_clock")
        # The ninth clock belongs to the controller. NACK terminates this
        # read; unrelated clocks must not finish a stale byte-1 counter.
        p.emit(wait_pin(SCL, 1))
        p.branch("jpin", "search", SDA, 1)
        p.emit(wait_pin(SCL, 0))
    p.emit(count(bit))
    p.label("data_clock")
    p.emit(wait_pin(SCL, 1), wait_pin(SCL, 0))
    p.branch("loop", "data_clock")
    p.emit(set_pin(EVENT, 1))
    p.label("park")
    p.branch("jmp", "park")
    return p.finish()
