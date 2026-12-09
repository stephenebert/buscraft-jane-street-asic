# SPDX-License-Identifier: Apache-2.0
"""Four-byte SPI controller programs on the production Build 7 assembler."""

from tools import protocol_program as p
from tools.hardware_profile import WIDE
from ..spi_uart.firmware import report

TX = bytes.fromhex("03 AC 70 4D")


def program(mode):
    if mode not in range(4):
        raise ValueError("SPI mode must be 0..3")
    idle, phase = divmod(mode, 2)
    lead = p.set_pin(2, 1 - idle)
    trail = p.set_pin(2, idle)
    a = p.Assembler(WIDE, instruction_set=p.SHARED_INSTRUCTION_SET)
    a.emit(p.out(8 | (idle << 2)), p.direction(13), p.limit(256))
    for index, byte in enumerate(TX):
        a.emit(p.load(p.reverse_byte(byte)), p.count(8))
        if index == 0:
            a.emit(p.set_pin(3, 0))
            if phase:
                a.emit(p.wait(8))
        label = f"byte_{index}"
        a.label(label)
        # WAIT n lasts n+1 clocks. IN reads the synchronized input from
        # two clocks earlier. Each branch back to the loop costs one clock.
        if phase:
            # Launch MOSI one clock after the leading edge. Sample on the trailing edge.
            a.emit(lead, p.shift(0), p.wait(7), trail, p.wait(0), p.in_bit(1), p.wait(5))
        else:
            # Present the first bit before the leading edge, as in the original mode 0.
            a.emit(p.shift(0), p.wait(6), lead, p.wait(0), p.in_bit(1), p.wait(6), trail)
        a.branch("loop", label)
        if index == len(TX) - 1:
            a.emit(p.wait(0 if phase else 8), p.set_pin(3, 1))
        a.emit(p.data_store(index))
    return report(a, len(TX))


def image(mode):
    return "".join(f"{word:04x}\n" for word in program(mode))
