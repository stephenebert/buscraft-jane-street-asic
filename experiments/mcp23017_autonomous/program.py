# SPDX-License-Identifier: Apache-2.0
"""Autonomous, bounded MCP23017 input-event stimulus on the public chip ISA.

The chip observes I2C on P0/SDA and P1/SCL, drives one external MCP23017
input through P2, and leaves P3 available to observe that peripheral's IRQ.
It does not implement an MCP23017, service its transactions, or stretch SCL.

The qualified trigger accepts one expected transfer: START, 0x40+ACK,
0x0e+ACK, repeated START, 0x41+ACK. Twelve complete data clock cycles then
place the event after Port A's eight data bits, its controller ACK, and
three Port B data bits. The pending input event can therefore be created
during the original uninterrupted 16-bit INTF read, after Port A's flags
have already been transmitted. The physical edge-to-output latency comes
from the unchanged core and must be measured by the bench.

This is a one-shot qualified stimulus for an initially idle, single-master
bus. Unexpected bytes/target NACKs fault; malformed framing and recovery
are outside this bounded fixture. The peer owns normal bus timing. No host
command is required after arming. The event output remains driven until the
watchdog expires (4095 * 256 clocks) or an explicit post-test stop/reset.
"""

from tools.protocol_program import (
    Assembler, count, direction, in_bit, limit, out, set_pin, skip_ne, trap,
    wait_pin,
)


SDA, SCL, EVENT, IRQ = 0, 1, 2, 3
CONDITIONS = ("no_event", "before_handler", "during_intfb")
WATCHDOG_UNITS = 4095
DATA_CLOCKS_BEFORE_EVENT = 12


def _start(p, prefix):
    p.emit(wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    p.branch("jpin", prefix + "_low", SCL, 1)
    p.emit(trap())
    p.label(prefix + "_low")
    p.emit(wait_pin(SCL, 0))


def _receive_and_check_ack(p, value, prefix):
    """Enter after the previous SCL fall; leave after this byte's ACK fall."""
    p.emit(count(8))
    p.label(prefix + "_bit")
    p.emit(wait_pin(SCL, 1), in_bit(SDA), wait_pin(SCL, 0))
    p.branch("loop", prefix + "_bit")
    p.emit(skip_ne(value))
    p.branch("jmp", prefix + "_matched")
    p.emit(trap())
    p.label(prefix + "_matched")
    p.emit(wait_pin(SCL, 1))
    p.branch("jpin", prefix + "_ack", SDA, 0)
    p.emit(trap())
    p.label(prefix + "_ack")
    p.emit(wait_pin(SCL, 0))


def firmware(condition, half_period_clocks=100):
    """Return a public-ISA Program for one of the three declared controls.

    ``half_period_clocks`` records the peer timing contract: integer clock
    phases of at least 12 core clocks. It does not create a blind delay or
    alter the trigger. The first experiment uses 100 clocks per phase; this
    generator alone does not establish another rate's timing compliance.
    """
    if condition not in CONDITIONS:
        raise ValueError("unknown autonomous MCP23017 stimulus condition")
    if (type(half_period_clocks) is not int or
            not 12 <= half_period_clocks <= 4097):
        raise ValueError("half period must be an integer from 12 through 4097")

    p = Assembler()
    p.emit(out(0), direction(1 << EVENT), limit(WATCHDOG_UNITS))
    if condition == "before_handler":
        p.emit(set_pin(EVENT, 1))
    elif condition == "during_intfb":
        _start(p, "start")
        _receive_and_check_ack(p, 0x40, "write_address")
        _receive_and_check_ack(p, 0x0E, "intf_pointer")
        _start(p, "repeated_start")
        _receive_and_check_ack(p, 0x41, "read_address")
        p.emit(count(DATA_CLOCKS_BEFORE_EVENT))
        p.label("intf_data_clock")
        p.emit(wait_pin(SCL, 1), wait_pin(SCL, 0))
        p.branch("loop", "intf_data_clock")
        p.emit(set_pin(EVENT, 1))

    # HALT would release P2 and could create another device input transition.
    # A running one-shot park retains the requested level without bus holds.
    p.label("park")
    p.branch("jmp", "park")
    return p.finish()
