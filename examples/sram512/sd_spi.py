# SPDX-License-Identifier: Apache-2.0
"""SPI idle-state CMD0/CMD8 card profile for the post-freeze build 5 trial."""
from itertools import groupby

from tools.protocol_program import (
    EDGE_INSTRUCTION_SET,
    Assembler,
    acc_load,
    acc_xor_rx,
    copy_rx,
    count,
    crc_msb,
    direction,
    in_bit,
    out,
    rx_from_acc,
    set_pin,
    shift,
    skip_ne,
    wait_pin,
)

MOSI, MISO, SCLK, CS = range(4)


def assemble():
    p = Assembler("flex-sram-512", instruction_set=EDGE_INSTRUCTION_SET)

    def jump(label):
        p.branch("jmp", label)

    def eq(value, label):
        p.emit(skip_ne(value))
        jump(label)

    def require(value, otherwise):
        label = f"matched_{len(p.words)}"
        eq(value, label)
        jump(otherwise)
        p.label(label)

    def rx():
        lab = f"read_{len(p.words)}"
        p.emit(count(8))
        p.label(lab)
        p.emit(wait_pin(SCLK, 0), wait_pin(SCLK, 1), in_bit(MOSI))
        p.branch("loop", lab)

    def checksum_advance():
        # Store the CRC7 remainder in ACC[7:1]. x^7 + x^3 + 1 is left-aligned as 0x12.
        p.emit(acc_xor_rx(), *([crc_msb(0x12)] * 8))

    def clocks(n):
        lab = f"clocks_{len(p.words)}"
        if n > 1:
            p.emit(count(n))
        p.label(lab)
        p.emit(wait_pin(SCLK, 1), wait_pin(SCLK, 0))
        if n > 1:
            p.branch("loop", lab)

    def start_response():
        p.emit(wait_pin(SCLK, 0))
        clocks(8)  # one Ncr padding octet (MISO pulled high)
        p.emit(direction(2))

    def fixed(*octets):
        for level, group in groupby("".join(f"{v:08b}" for v in octets)):
            reps = len(list(group))
            p.emit(set_pin(MISO, int(level)))
            clocks(reps)

    def idle(label):
        p.label(label)
        p.emit(direction(0), out(2), wait_pin(CS, 1), wait_pin(CS, 0))
        rx()

    idle("power_on")
    eq(0x40, "cmd0")
    jump("power_on")
    idle("spi_idle")
    eq(0x40, "cmd0")
    eq(0x48, "cmd8")
    jump("spi_idle")
    p.label("cmd0")
    for _ in range(4):
        rx()
        require(0, "power_on")
    rx()
    require(0x95, "power_on")
    start_response()
    fixed(1)
    jump("spi_idle")
    p.label("cmd8")
    # Index 0x48 is still in RX. Inspect and checksum every argument byte.
    p.emit(acc_load(0))
    checksum_advance()
    for value in (0, 0, 1):
        rx()
        require(value, "spi_idle")
        checksum_advance()
    rx()
    p.emit(
        copy_rx(reverse=True)
    )  # preserves any 8-bit check pattern in TX through CRC validation and R7 prefix
    checksum_advance()
    rx()
    p.emit(acc_xor_rx(), rx_from_acc())
    eq(1, "r7")  # (CRC7 << 1 | 1) XOR (CRC7 << 1) leaves the end bit
    start_response()
    fixed(0x09)
    jump("spi_idle")
    p.label("r7")
    start_response()
    fixed(1, 0, 0, 1)
    p.emit(count(8))
    p.label("echo_pattern")
    p.emit(shift(MISO), wait_pin(SCLK, 1), wait_pin(SCLK, 0))
    p.branch("loop", "echo_pattern")
    jump("spi_idle")
    return p.finish()
