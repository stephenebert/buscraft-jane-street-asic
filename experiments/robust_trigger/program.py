# SPDX-License-Identifier: Apache-2.0
"""Bounded, resynchronizing I2C event recipe for the unchanged public ISA.

P0/P1 observe SDA/SCL; only P2 is driven. The one-shot program searches for
a START, the selected write address and pointer, a repeated START and the
selected read address. Mismatching bytes and NACKs return to START search.
The pointer's first bit additionally observes STOP, so an address-only
write followed by STOP cannot leave the byte receiver misaligned.

This is the candidate for plan.json's declared legal prefixes, not a claim
to recover every arbitrary mid-byte abort or implement a general I2C
decoder. The physical edge window must be established by the external wire
observer. No host command is used after initial arming.
"""

from tools.protocol_program import (
    Assembler, count, direction, in_bit, limit, out, set_pin, skip_ne,
    wait_pin,
)


SDA, SCL, EVENT = 0, 1, 2
WATCHDOG_UNITS = 4095


def _integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} through {high}")
    return value


def _start(p, prefix):
    """Require an observed SDA fall while SCL stays high, then its fall.

    Returning to SDA-high search whenever SCL is low prevents an ordinary
    low data bit from being mistaken for START after an unmatched byte.
    The second SCL check covers its fall between the two preceding tests.
    """
    p.label(prefix)
    p.emit(wait_pin(SDA, 1))
    p.label(prefix + "_high")
    p.branch("jpin", prefix, SCL, 0)
    p.branch("jpin", prefix + "_high", SDA, 1)
    p.branch("jpin", "search", SCL, 0)
    p.emit(wait_pin(SCL, 0))


def _check_and_ack(p, value, prefix):
    p.emit(skip_ne(value))
    p.branch("jmp", prefix + "_matched")
    p.branch("jmp", "search")
    p.label(prefix + "_matched")
    p.emit(wait_pin(SCL, 1))
    p.branch("jpin", "search", SDA, 1)
    p.emit(wait_pin(SCL, 0))


def _receive(p, value, prefix):
    p.emit(count(8))
    p.label(prefix + "_bit")
    p.emit(wait_pin(SCL, 1), in_bit(SDA), wait_pin(SCL, 0))
    p.branch("loop", prefix + "_bit")
    _check_and_ack(p, value, prefix)


def _pointer(p, value):
    # STOP begins as if the pointer's first bit were zero. Observe both
    # wires during this high phase instead of blocking solely on SCL fall.
    p.emit(wait_pin(SCL, 1), in_bit(SDA))
    p.branch("jpin", "pointer_first_zero", SDA, 0)
    p.emit(wait_pin(SCL, 0))
    p.branch("jmp", "pointer_tail")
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
    _check_and_ack(p, value, "pointer")


def firmware(recipe):
    """Compile one bounded recipe into a 61-word public-ISA Program.

    ``data_byte`` is zero based; ``fall_in_byte`` is one through eight.
    The intervening ninth ACK clock is included automatically. Program
    timing is signal driven; the recipe does not choose an assumed bus rate.
    """
    if not isinstance(recipe, dict):
        raise ValueError("recipe must be a dictionary")
    allowed = {"id", "address", "pointer", "data_byte", "fall_in_byte",
               "output_pin", "output_level"}
    if set(recipe) - allowed:
        raise ValueError("unknown recipe fields")
    address = _integer(recipe.get("address"), 0, 127, "address")
    pointer = _integer(recipe.get("pointer"), 0, 255, "pointer")
    data_byte = _integer(recipe.get("data_byte"), 0, 27, "data_byte")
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
    p.emit(count(data_byte * 9 + bit))
    p.label("data_clock")
    p.emit(wait_pin(SCL, 1), wait_pin(SCL, 0))
    p.branch("loop", "data_clock")
    p.emit(set_pin(EVENT, 1))
    p.label("park")
    p.branch("jmp", "park")
    return p.finish()
