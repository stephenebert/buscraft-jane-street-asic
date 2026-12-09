# SPDX-License-Identifier: Apache-2.0
"""Clause 22 target. The only stored data is the live word in W."""

from tools.protocol_program import (
    Assembler, acc_add_rx, acc_load, copy_rx, count, direction, in_bit,
    out, rx_from_acc, shift, skip_ne, wait_pin, word_load, word_read,
)

MDC, MDIO = 0, 1


def assemble(seed: bytes) -> list[int]:
    # The firmware is independent of the peer's chosen data.
    p = Assembler("flex-quad-wide-v1", instruction_set="word16-v1")

    def receive(field, bits):
        p.emit(count(bits))
        p.label(field)
        p.emit(wait_pin(MDC, 0), wait_pin(MDC, 1), in_bit(MDIO))
        p.branch("loop", field)

    def transmit(field):
        # Launch the next bit after the preceding bit's sampling edge.
        p.emit(count(8))
        p.label(field)
        p.emit(wait_pin(MDC, 0), wait_pin(MDC, 1), shift(MDIO))
        p.branch("loop", field)

    p.emit(direction(0))
    p.label("sync")
    p.emit(count(32))
    p.label("preamble")
    p.emit(wait_pin(MDC, 0), wait_pin(MDC, 1))
    p.branch("jpin", "sync", MDIO, 0)
    p.branch("loop", "preamble")

    # Idle clocks also read high. The first zero begins ST=01.
    p.label("start")
    p.emit(wait_pin(MDC, 0), wait_pin(MDC, 1))
    p.branch("jpin", "start", MDIO, 1)
    receive("header", 8)  # Second start bit, opcode, five-bit PHY address.
    p.emit(skip_ne(0b1_01_00001))
    p.branch("jmp", "write")
    p.emit(skip_ne(0b1_10_00001))
    p.branch("jmp", "read")
    p.branch("jmp", "sync")

    p.label("write")
    p.emit(acc_load(0), rx_from_acc())
    receive("reg_and_ta", 7)
    p.emit(skip_ne(0b10000_10))
    p.branch("jmp", "accept")
    p.branch("jmp", "sync")
    p.label("accept")
    receive("upper", 8)
    p.emit(acc_add_rx())  # ACC was cleared before the register address.
    receive("lower", 8)
    p.emit(word_load())
    p.branch("jmp", "sync")

    p.label("read")
    p.emit(acc_load(0), rx_from_acc())
    receive("reg", 5)
    p.emit(skip_ne(16))
    p.branch("jmp", "reply")
    p.branch("jmp", "sync")
    p.label("reply")
    # Prepare the MSB-first high byte without disturbing the saved word.
    p.emit(word_read(), rx_from_acc(), copy_rx(reverse=True), out(0))
    p.emit(wait_pin(MDC, 0), wait_pin(MDC, 1), direction(1 << MDIO))
    transmit("tx_high")
    p.emit(word_read(), copy_rx(reverse=True))
    transmit("tx_low")
    p.emit(wait_pin(MDC, 0), wait_pin(MDC, 1), direction(0))
    p.branch("jmp", "sync")
    return p.finish().words
