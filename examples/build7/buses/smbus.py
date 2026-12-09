# SPDX-License-Identifier: Apache-2.0
"""Downloadable firmware for the non-PEC SMBus command-capacity family."""

from tools.protocol_program import (
    Assembler,
    acc_add_rx,
    acc_load,
    copy_rx,
    count,
    direction,
    in_bit,
    out,
    rx_from_acc,
    set_pin,
    shift,
    skip_ne,
    wait_pin,
)

SCL, SDA = 0, 1
ADDRESS = 0x2A


def receive(p, field):
    """Receive eight MSB-first bits and leave the PC in the ninth low phase."""
    p.emit(count(8), wait_pin(SCL, 0))
    p.label("read_" + field)
    p.emit(wait_pin(SCL, 1), in_bit(SDA), wait_pin(SCL, 0))
    p.branch("loop", "read_" + field)


def acknowledge(p):
    p.emit(
        set_pin(SDA, 1, enable=True),
        wait_pin(SCL, 1),
        wait_pin(SCL, 0),
        set_pin(SDA, 0, enable=True),
    )


def reject_unless(p, byte, field):
    p.emit(skip_ne(byte))
    p.branch("jmp", "accept_" + field)
    p.branch("jmp", "nack")
    p.label("accept_" + field)


def transmit(p, field):
    """Move reversed TX to open-drain SDA, then let the controller ACK."""
    p.emit(count(8))
    p.label("write_" + field)
    p.emit(shift(SDA, enable=True, invert=True), wait_pin(SCL, 1), wait_pin(SCL, 0))
    p.branch("loop", "write_" + field)
    p.emit(set_pin(SDA, 0, enable=True), wait_pin(SCL, 1))


OFFSETS = {
    0x12: 0x01,
    0x24: 0x22,
    0x36: 0x39,
    0x48: 0x40,
    0x5A: 0x83,
    0x6C: 0xA7,
    0x7E: 0xFE,
    0x90: 0x53,
}


def assemble():
    commands = list(OFFSETS.items())
    p = Assembler("flex-quad-wide-v1", instruction_set="byte-ops-v1")
    p.emit(out(0), direction(0))
    p.label("idle")
    p.emit(wait_pin(SCL, 1))
    p.label("start")
    p.branch("jpin", "idle", SCL, 0)
    p.branch("jpin", "start", SDA, 1)
    receive(p, "address_write")
    reject_unless(p, ADDRESS << 1, "address_write")
    acknowledge(p)

    receive(p, "command")
    for command, _ in commands:
        p.emit(skip_ne(command))
        p.branch("jmp", f"offset_{command:02x}")
    p.branch("jmp", "nack")
    for index, (command, offset) in enumerate(commands):
        p.label(f"offset_{command:02x}")
        p.emit(acc_load(offset))
        if index + 1 < len(commands):
            p.branch("jmp", "command_ack")
    p.label("command_ack")
    acknowledge(p)

    receive(p, "input_low")
    # Keep the transformed low byte in TX while receiving the high byte in RX.
    p.emit(acc_add_rx(), rx_from_acc(), copy_rx(reverse=True), acc_load(0))
    acknowledge(p)
    receive(p, "input_high")
    p.emit(acc_add_rx())
    acknowledge(p)

    # The controller raises SCL with SDA released before issuing START again.
    # A STOP here instead (SDA rises with SCL high) sends us back to idle.
    p.label("restart_clock")
    p.emit(wait_pin(SCL, 1))
    p.branch("jpin", "restart", SDA, 1)
    p.branch("jmp", "stop_rise")
    p.label("restart")
    p.branch("jpin", "restart_clock", SCL, 0)
    p.branch("jpin", "restart", SDA, 1)
    receive(p, "address_read")
    reject_unless(p, (ADDRESS << 1) | 1, "address_read")
    acknowledge(p)

    transmit(p, "reply_low")
    # If the controller NACKs the first reply byte, wait for STOP instead of
    # starting the second byte. Normal SMBus Process Call ACKs the first byte.
    p.branch("jpin", "end_ack", SDA, 1)
    p.emit(wait_pin(SCL, 0), rx_from_acc(), copy_rx(reverse=True))
    transmit(p, "reply_high")
    p.label("end_ack")
    p.emit(wait_pin(SCL, 0))
    p.branch("jmp", "stop_clock")

    p.label("nack")
    p.emit(wait_pin(SCL, 1), wait_pin(SCL, 0))
    p.label("stop_clock")
    p.emit(wait_pin(SCL, 1))
    p.branch("jpin", "stop_rise", SDA, 0)
    p.emit(wait_pin(SCL, 0))
    p.branch("jmp", "stop_clock")
    p.label("stop_rise")
    p.branch("jpin", "stop_clock", SCL, 0)
    p.branch("jpin", "stop_rise", SDA, 0)
    p.branch("jmp", "start")
    return p.finish()
