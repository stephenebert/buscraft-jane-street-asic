# SPDX-License-Identifier: Apache-2.0
"""Fixed-address TM1637 write target. The firmware contains no segment values."""

from tools.protocol_program import (Assembler, copy_rx, count, direction, in_bit,
                                    out, set_pin, shift, skip_ne, wait, wait_pin)

CLK, DIO, SEG, STROBE = range(4)


def receive(p, field):
    # Leave CLK low following bit 7. Right shifts reconstruct an LSB-first byte.
    p.emit(count(8))
    p.label(field)
    p.emit(wait_pin(CLK, 1), in_bit(DIO, right=True), wait_pin(CLK, 0))
    p.branch("loop", field)


def ack(p):
    # DIO's output latch stays at zero. Allow the controller to let go first.
    p.emit(wait(15), set_pin(DIO, 1, enable=True), wait_pin(CLK, 1),
           wait_pin(CLK, 0), set_pin(DIO, 0, enable=True))


def stop(p):
    p.emit(wait_pin(CLK, 1), wait_pin(DIO, 1))


def assemble(seed: bytes) -> list[int]:
    p = Assembler("flex-quad-wide-v1", instruction_set="byte-ops-v1")
    p.emit(out(0), direction((1 << SEG) | (1 << STROBE)))
    p.label("idle")
    p.emit(wait_pin(CLK, 1), wait_pin(DIO, 1))
    p.label("start")
    p.branch("jpin", "idle", CLK, 0)
    p.branch("jpin", "start", DIO, 1)
    p.emit(wait_pin(CLK, 0))
    receive(p, "command")
    p.emit(skip_ne(0x44))
    p.branch("jmp", "fixed_address")
    p.emit(skip_ne(0xC0))
    p.branch("jmp", "digit_zero")

    # Unimplemented commands consume clock 9 without driving DIO.
    p.emit(wait_pin(CLK, 1), wait_pin(CLK, 0))
    p.branch("jmp", "finish")
    p.label("fixed_address")
    ack(p)
    p.label("finish")
    stop(p)
    p.branch("jmp", "idle")

    p.label("digit_zero")
    ack(p)
    receive(p, "segments")
    ack(p)
    stop(p)
    # Report exactly the live byte from RX. This local port is outside TM1637.
    p.emit(copy_rx(), count(8))
    p.label("report")
    p.emit(shift(SEG), set_pin(STROBE, 1), set_pin(STROBE, 0))
    p.branch("loop", "report")
    p.emit(set_pin(SEG, 0))
    p.branch("jmp", "idle")
    return p.finish().words
