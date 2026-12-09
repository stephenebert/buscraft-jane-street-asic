# SPDX-License-Identifier: Apache-2.0
"""Clock-specific programs without changing the historical firmware generators."""
from tools.protocol_program import Assembler, direction, halt, in_bit, limit, out, pause, set_pin, shift, wait
from tools.uart_program import uart_program
from experiments.spi_recovery.program import spi_recovery_program


def factor(clock_hz):
    if type(clock_hz) is not int or clock_hz not in (20_000_000, 40_000_000):
        raise ValueError('clock_hz must be 20000000 or 40000000')
    return clock_hz // 20_000_000


def spi(clock_hz):
    return spi_recovery_program(watchdog=256 * factor(clock_hz))


def uart(clock_hz, protocol):
    multiplier = factor(clock_hz)
    if protocol not in ('spi', 'jtag'):
        raise ValueError('unknown protocol')
    payload, period = (b'IRQ READY\r\n', 128) if protocol == 'spi' else (b'JG', 64)
    words = uart_program(payload, period * multiplier, 'flex-v3')
    words[-1] = 0x3001
    return words


def jtag(clock_hz):
    """Keep TCK high/low times, including each routine's instruction overhead.

    TMS iterations take 13 clocks at 20 MHz or 26 at 40 MHz. Data iterations take
    14 or 28. Their high times remain 200 ns and 250 ns respectively; low is 450 ns.
    Host pauses and loader service have no whole-session throughput guarantee.
    """
    multiplier = factor(clock_hz)
    setup, tms_high, data_high, low = (2, 2, 2, 2) if multiplier == 1 else (6, 6, 7, 7)
    p = Assembler('flex-v3')
    p.emit(out(2), direction(7), limit(0), pause(), halt())
    p.label('tms')
    p.emit(shift(1), wait(setup), set_pin(0, 1), wait(tms_high), set_pin(0, 0), wait(low))
    p.branch('loop', 'tms')
    p.emit(pause(), halt())
    p.label('data')
    p.emit(shift(2), wait(setup), set_pin(0, 1), wait(data_high), in_bit(3, right=True),
           set_pin(0, 0), wait(low))
    p.branch('loop', 'data')
    p.emit(pause(), halt())
    p.label('last')
    p.emit(set_pin(1, 1), shift(2), wait(setup), set_pin(0, 1), wait(data_high),
           in_bit(3, right=True), set_pin(0, 0), wait(low), pause(), halt())
    return p.finish()
