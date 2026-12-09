# SPDX-License-Identifier: Apache-2.0
"""Downloadable PS/2 keyboard-to-host byte transmitter for Buscraft.

P0 is Clock and P1 is Data.  All output latches stay zero: enabling a pin
pulls its line low and disabling it releases the line to an external pull-up.
Each image sends one byte, releases both lines, and pauses for the host.  An
ordinary RESUME then executes HALT.  Reload between bytes through the loader.

At 50 MHz the 2,000-clock halves and at 40 MHz the default 1,600-clock halves are 40 us.  Each changed data bit is
placed at the midpoint of Clock high.  The initial bus-idle qualification
polls each line every 200 ns for at least 50 us.
It supports inhibition before a frame; host intervention during transmission,
command reception and abort/retry are deliberately not implemented.  See
docs/postfreeze-protocol-plan.md for the predeclared scope and controls.
"""

from typing import Optional

from tools.hardware_profile import WIDE
from tools.protocol_program import (
    Assembler,
    Program,
    count,
    direction,
    halt,
    limit,
    load,
    out,
    pause,
    set_pin,
    shift,
    wait,
    wait_pin,
)

CLOCK, DATA = 0, 1
WATCHDOG_UNITS = 512


def ps2_device_program(
    byte: int,
    *,
    profile="flex-v3",
    half_period: Optional[int] = None,
    parity_error: bool = False,
    bad_stop: bool = False,
) -> Program:
    """Assemble one LSB-first, odd-parity PS/2 device-to-host frame.

    ``half_period`` is an even number of core clocks; values other than the
    nominal 1,600 (40 MHz) or 2,000 (50 MHz) are useful for timing controls, not conformance guarantees.
    ``parity_error`` flips the parity bit and ``bad_stop`` drives stop low.
    These options deliberately generate protocol faults using valid firmware.

    The watchdog bounds an inhibited start to about 3.277 ms at either clock.  It is disarmed only after the outputs have been released.
    """
    wide = profile == WIDE
    if half_period is None:
        half_period = 2000 if wide else 1600
    if type(byte) is not int or not 0 <= byte <= 255:
        raise ValueError("byte must be an integer from 0 through 255")
    if type(half_period) is not int or not 8 <= half_period <= 4096 or half_period % 2:
        raise ValueError("half_period must be an even integer from 8 through 4096 clocks")
    if type(parity_error) is not bool or type(bad_stop) is not bool:
        raise ValueError("parity_error and bad_stop must be boolean")

    middle = half_period // 2
    parity = (1 ^ (bin(byte).count("1") & 1)) ^ parity_error
    p = Assembler(profile)
    p.emit(limit(640 if wide else WATCHDOG_UNITS), out(0), direction(0))
    p.label("await_idle")
    p.emit(wait_pin(CLOCK, 1), wait_pin(DATA, 1), count(250))
    p.label("qualify_idle")
    p.branch("jpin", "await_idle", CLOCK, 0)
    p.branch("jpin", "await_idle", DATA, 0)
    # Two JPINs + WAIT + LOOP take ten clocks at 50 MHz or eight at 40 MHz.
    # A low sample restarts the whole qualification rather than its counter.
    p.emit(wait(6 if wide else 4))
    p.branch("loop", "qualify_idle")

    p.emit(load(byte), count(8))
    p.label("start")
    p.emit(set_pin(DATA, 1, enable=True), wait(middle - 2))
    p.emit(set_pin(CLOCK, 1, enable=True), wait(half_period - 2))
    p.emit(set_pin(CLOCK, 0, enable=True), wait(middle - 2))

    p.label("data_bit")
    p.emit(shift(DATA, enable=True, invert=True), wait(middle - 2))
    p.emit(set_pin(CLOCK, 1, enable=True), wait(half_period - 2))
    p.emit(set_pin(CLOCK, 0, enable=True), wait(middle - 3))
    # Include this LOOP's clock in the second part of Clock high, including
    # its last iteration, so the following parity bit has the same timing.
    p.branch("loop", "data_bit")

    p.label("parity")
    p.emit(set_pin(DATA, 1 - parity, enable=True), wait(middle - 2))
    p.emit(set_pin(CLOCK, 1, enable=True), wait(half_period - 2))
    p.emit(set_pin(CLOCK, 0, enable=True), wait(middle - 2))

    p.label("stop")
    p.emit(set_pin(DATA, int(bad_stop), enable=True), wait(middle - 2))
    p.emit(set_pin(CLOCK, 1, enable=True), wait(half_period - 2))
    p.emit(set_pin(CLOCK, 0, enable=True), wait(half_period - 2))
    p.label("release")
    p.emit(direction(0), limit(0), pause(), halt())
    return p.finish()
