# SPDX-License-Identifier: Apache-2.0
"""Experimental timing change. Without the nine extra checks, reproduce the old image."""
from examples.build6.serial import spi
from tools import protocol_program as p
from tools.hardware_profile import WIDE


def assemble(extra):
    a = p.Assembler(WIDE, instruction_set=p.WORD_INSTRUCTION_SET)

    def check_select():
        a.branch("jpin", "release", spi.CS, 1)

    def poll(label, level):
        a.label(label)
        check_select()
        a.branch("jpin", label, spi.SCLK, 1 - level)

    a.label("release")
    a.emit(p.direction(0), p.out(0), p.limit(0), p.wait_pin(spi.CS, 1),
           p.wait_pin(spi.CS, 0), p.limit(2048), p.acc_load(1), p.rx_from_acc(),
           p.acc_load(0), p.count(7), p.direction(spi.DRIVE_MISO))
    for bit in range(8):
        poll(f"low_{bit}", 0)
        poll(f"high_{bit}", 1)
        a.branch("jpin", f"step_{bit}", spi.MOSI, 0)
        a.emit(p.acc_xor_rx())
        if extra:
            check_select()  # A high input now costs two extra ticks, preserving poll phase.
        a.label(f"step_{bit}")
        a.emit(p.crc_lsb(0xE0))
    a.emit(p.tx_from_acc())
    poll("first_low", 0)
    check_select()
    a.emit(p.shift(spi.MISO))
    poll("first_high", 1)
    if extra:
        check_select()  # Match the one-clock loop branch on subsequent reply bits.
    poll("next_low", 0)
    check_select()
    a.emit(p.shift(spi.MISO))
    poll("next_high", 1)
    a.branch("loop", "next_low")
    poll("last_low", 0)
    a.emit(p.set_pin(spi.MISO, 0, enable=True), p.wait_pin(spi.CS, 1))
    a.branch("jmp", "release")
    return "".join(f"{word:04x}\n" for word in a.finish().words).encode()
