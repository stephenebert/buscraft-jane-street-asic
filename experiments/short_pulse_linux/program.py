# SPDX-License-Identifier: Apache-2.0
"""A finite GPA0 pulse after the common first-INTF read prefix, on flex-v3.

The public pin is raised only by the engine, never by the guest or peer model.
Both delay and width are measured in continuously executed core clocks. The
delay retains the existing synchronizer/recognition latency; pulse width is
the exact distance between executed high and low SET instructions.
"""
from experiments.robust_trigger.program import EVENT, WATCHDOG_UNITS, _receive, _start
from experiments.transaction_lifetime.program import _pointer
from tools.protocol_program import Assembler, direction, limit, out, set_pin, wait, validate_words
from tools.uart_program import uart_program

TRIGGER_ENGINE = 1
TRIGGER_MAPPING = (6, 4, 1, 7)
TRIGGER_WRITABLE_MASK = 4
UART_ENGINE = 0
UART_MAPPING = (3, 0, 2, 5)
UART_WRITABLE_MASK = 1
UART_PAYLOAD = b"IRQ READY\r\n"
UART_PERIOD_CLOCKS = 128
QUERY_COUNT = 1000


def _delay(code, clocks):
    while clocks:
        chunk = min(clocks, 4096)
        code.emit(wait(chunk - 1))
        clocks -= chunk


def firmware(delay_clocks, pulse_width_clocks=None, output_mode="pulse", *, clock_hz=20000000):
    if type(clock_hz) is not int or clock_hz not in (20000000, 40000000):
        raise ValueError("clock_hz must be 20000000 or 40000000")
    maximum_clocks = clock_hz // 500  # Keep the existing 2 ms recipe limit.
    if type(delay_clocks) is not int or not 1 <= delay_clocks <= maximum_clocks:
        raise ValueError("delay_clocks outside the selected clock's 2 ms limit")
    if output_mode not in ("pulse", "persistent", "none"):
        raise ValueError("output_mode must be pulse, persistent or none")
    if output_mode == "pulse":
        if type(pulse_width_clocks) is not int or not 1 <= pulse_width_clocks <= maximum_clocks:
            raise ValueError("pulse_width_clocks outside the selected clock's 2 ms limit")
    elif pulse_width_clocks is not None:
        raise ValueError("non-pulse programs must not supply a width")
    code = Assembler("flex-v3")
    code.emit(out(0), direction(1 << EVENT), limit(WATCHDOG_UNITS))
    _start(code, "search")
    _receive(code, 0x40, "write_address")
    _pointer(code, 0x0e)
    _start(code, "repeated_start")
    _receive(code, 0x41, "read_address")
    code.label("delay")
    _delay(code, delay_clocks)
    if output_mode != "none":
        code.emit(set_pin(EVENT, 1))
    if output_mode == "pulse":
        _delay(code, pulse_width_clocks - 1)
        code.emit(set_pin(EVENT, 0))
    code.label("park")
    code.branch("jmp", "park")
    return code.finish()


def uart_firmware(period_clocks=UART_PERIOD_CLOCKS):
    if type(period_clocks) is not int or period_clocks not in (128, 256):
        raise ValueError("UART bit period must be 128 or 256 clocks")
    words = uart_program(UART_PAYLOAD, period_clocks, "flex-v3")
    words[-1] = 0x3001  # Repeat the unchanged generated payload after DIR.
    return validate_words(words, "flex-v3")
