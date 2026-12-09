# SPDX-License-Identifier: Apache-2.0
"""Firmware for the original two-engine experiment."""
from tools.protocol_program import spi_master_program, i2c_read_program
from tools.uart_program import uart_program
from experiments.transaction_lifetime.program import firmware as trigger_program

MESSAGE = b'IRQ READY\r\n'
PERIOD = 128
RECIPE = dict(address=32, pointer=14, data_byte=1, fall_in_byte=3,
              output_pin=2, output_level=1)


def long_uart(payload=MESSAGE, period=PERIOD):
    if not isinstance(payload, bytes) or not 1 <= len(payload) <= 14:
        raise ValueError('one through fourteen bytes required')
    if type(period) is not int or not 3 <= period <= 4097:
        raise ValueError('period must be 3..4097 core clocks')
    return uart_program(payload, period, "flex-v2")


def programs():
    return {
        'long_uart': long_uart(),
        'uart': uart_program(b'Hi', 20),
        'spi': spi_master_program(0xA5, half_period=12),
        'i2c': i2c_read_program(0x20, half_period=10),
        'trigger': trigger_program(RECIPE).words,
    }
