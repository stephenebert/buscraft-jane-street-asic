# SPDX-License-Identifier: Apache-2.0
"""Autonomous open-drain stretch scheduled from a counted SCL falling edge.

This program is a bus stimulus alongside a controller/target, not an addressed
I2C target. The caller arms it during bus idle and declares the counted edge.
There is no host operation after arm. ``hold_clocks`` measures the engine's
own low-drive duration; part of it can overlap the controller's ordinary low
phase. Trigger latency includes the existing input synchronizers and ISA steps.
"""

from tools.protocol_program import (
    Assembler, count, direction, halt, limit, out, set_pin, wait, wait_pin,
)


def firmware(falling_edge, hold_clocks, scl_pin=1, watchdog_units=1024):
    """Return a 10/11-word program; N=1..255, hold=1..4097 core clocks.

    The whole-run watchdog includes time waiting for the trigger. Output data
    stays zero; only the SCL output-enable bit is asserted and then released.
    The controller's low phase must accommodate the declared trigger latency.
    """
    if type(falling_edge) is not int or not 1 <= falling_edge <= 255:
        raise ValueError("falling_edge must be an integer from 1 through 255")
    if type(scl_pin) is not int or not 0 <= scl_pin <= 3:
        raise ValueError("scl_pin must be an integer from 0 through 3")
    if type(hold_clocks) is not int or not 1 <= hold_clocks <= 4097:
        raise ValueError("hold_clocks must be an integer from 1 through 4097")
    if type(watchdog_units) is not int or not 1 <= watchdog_units <= 4095:
        raise ValueError("watchdog_units must be an integer from 1 through 4095")
    p = Assembler()
    p.emit(out(0), direction(0), limit(watchdog_units), count(falling_edge))
    p.label("fall")
    p.emit(wait_pin(scl_pin, 1), wait_pin(scl_pin, 0))
    p.branch("loop", "fall")
    p.emit(set_pin(scl_pin, 1, enable=True))
    if hold_clocks >= 2:
        p.emit(wait(hold_clocks - 2))
    p.emit(set_pin(scl_pin, 0, enable=True), halt())
    return p.finish()
