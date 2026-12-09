# SPDX-License-Identifier: Apache-2.0
"""LIN responder, fixed 19200 baud at 50 MHz; one open-drain bus on engine 2."""
from tools.protocol_program import (
    BYTE_INSTRUCTION_SET,
    Assembler,
    acc_add_rx,
    acc_load,
    acc_xor_rx,
    count,
    direction,
    in_bit,
    load,
    out,
    rx_from_acc,
    shift,
    skip_ne,
    tx_from_acc,
    wait,
    wait_pin,
)

PERIOD = 2604


def rx_byte(p, tag):
    p.emit(wait_pin(0, 0), wait(PERIOD // 2 - 2))
    p.branch("jpin", tag + "_bits", 0, 0)
    p.branch("jmp", "listen")
    p.label(tag + "_bits")
    p.emit(count(8), wait(PERIOD - 3))
    p.label(tag + "_sample")
    p.emit(in_bit(0, right=True), wait(PERIOD - 3))
    p.branch("loop", tag + "_sample")
    p.branch("jpin", tag + "_done", 0, 1)
    p.branch("jmp", "listen")
    p.label(tag + "_done")


def reply_byte(p, tag):
    # Output latch stays at zero. A dominant serial bit enables the open-drain driver.
    p.emit(count(8), direction(1), wait(PERIOD - 2))
    p.label(tag)
    p.emit(shift(0, enable=True, invert=True), wait(PERIOD - 3))
    p.branch("loop", tag)
    p.emit(direction(0), wait(PERIOD - 2))


def add_byte(p, tag, value):
    # RX begins with the live protected identifier, then holds the running LIN sum.
    # Repeated +1 makes carry visible as zero; in that case fold the carry to one.
    p.emit(count(value))
    p.label(tag)
    p.emit(
        acc_load(1), acc_add_rx(), rx_from_acc(), skip_ne(0), acc_load(1), rx_from_acc()
    )
    p.branch("loop", tag)


def assemble():
    p = Assembler("flex-quad-wide-v1", instruction_set=BYTE_INSTRUCTION_SET)
    p.emit(out(0), direction(0))
    p.label("listen")
    p.emit(wait_pin(0, 0), count(220))
    p.label("qualify_break")
    # Recheck for a recessive level every 131 clocks; zero-filled UART bytes cannot qualify.
    p.branch("jpin", "listen", 0, 1)
    p.emit(wait(128))
    p.branch("loop", "qualify_break")
    p.emit(wait_pin(0, 1))
    rx_byte(p, "sync")
    p.emit(skip_ne(0x55))
    p.branch("jmp", "get_pid")
    p.branch("jmp", "listen")
    p.label("get_pid")
    rx_byte(p, "pid")
    for pid in (0x92, 0x61):
        p.emit(skip_ne(pid))
        p.branch("jmp", f"pid_{pid:02x}")
    p.branch("jmp", "listen")
    for pid, payload in [(0x92, (0x3C, 0xA7)), (0x61, (0xC0, 0x5D))]:
        tag = f"pid_{pid:02x}"
        p.label(tag)
        p.emit(
            wait(PERIOD // 2 + 16)
        )  # finish the PID stop bit before asserting the response
        for i, value in enumerate(payload):
            p.emit(load(value))
            reply_byte(p, f"{tag}_data_{i}")
        for i, value in enumerate(payload):
            add_byte(p, f"{tag}_fold_{i}", value)
        p.emit(acc_load(255), acc_xor_rx(), tx_from_acc())
        reply_byte(p, tag + "_checksum")
        p.branch("jmp", "listen")
    return p.finish()
