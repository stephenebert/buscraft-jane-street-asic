"""Buscraft Build 7, one private-state I2C program for all four targets.

Limited to the experiment's two Linux request streams. The third register
read identifies the driver. No address, lane, timing or write-data hint is
used for identification. W holds LOW in its high byte and the prefix state
or device plus completed threshold-write count in its low byte.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "buscraft-jane-street-asic"))
from tools import protocol_program as op
from tools.hardware_profile import WIDE

SDA, SCL = 0, 1
HIGH, LOW = op.wait_pin(SCL, 1), op.wait_pin(SCL, 0)
DRIVE, RELEASE = op.direction(1), op.direction(0)
LM77, LM92 = 0x70, 0x90


def program():
    p = op.Assembler(WIDE, instruction_set=op.WORD_INSTRUCTION_SET)
    emit, label = p.emit, p.label

    def jump(dest):
        p.branch("jmp", dest)

    def pin(index, level, dest):
        p.branch("jpin", dest, index, level)

    def eq(value, dest):
        emit(op.skip_ne(value))
        jump(dest)

    def receive(n, tag):
        emit(op.count(n))
        label(tag)
        emit(HIGH, op.in_bit(SDA), LOW)
        p.branch("loop", tag)

    def initial(state):
        emit(op.acc_load(state), op.rx_from_acc(), op.acc_load(1), op.word_load())

    def reply(value):
        emit(op.load(op.reverse_byte(value >> 8)), op.acc_load(op.reverse_byte(value & 255)))
        jump("send")

    def flagged(tag, clear, asserted):
        # ACC still holds the high byte of W, the current LOW flag.
        label(tag)
        emit(op.rx_from_acc())
        eq(1, tag + "_low")
        reply(clear)
        label(tag + "_low")
        reply(asserted)

    emit(op.out(0), RELEASE, op.word_clear())
    label("idle")
    emit(op.wait_pin(SDA, 1), HIGH, op.wait_pin(SDA, 0))
    pin(SCL, 0, "idle")
    emit(LOW)
    receive(8, "address")
    eq(0x90, "write")
    label("nack")
    emit(RELEASE, HIGH, LOW)
    label("stop")
    emit(RELEASE, HIGH, op.wait_pin(SDA, 1))
    jump("idle")

    label("write")
    emit(DRIVE, HIGH, LOW, RELEASE)
    receive(8, "register")
    # Keep the register pointer in ACC across the repeated address.
    emit(DRIVE, op.acc_load(0), op.acc_xor_rx(), HIGH, LOW, RELEASE, HIGH)
    pin(SDA, 1, "one")
    for level, tag, change in ((0, "zero", "idle"), (1, "one", "restart")):
        label(tag)
        pin(SCL, 0, tag + "_data")
        pin(SDA, 1 - level, tag + "_edge")
        jump(tag)
        label(tag + "_edge")
        pin(SCL, 1, change)
        label(tag + "_data")
        emit(op.rx_from_acc())
        eq(4, tag + "_first")
        jump("unsupported")
        label(tag + "_first")
        emit(op.acc_load(level), op.rx_from_acc())
        jump("payload")

    label("restart")
    emit(LOW)
    receive(8, "read_address")
    eq(0x91, "read")
    jump("nack")
    label("read")
    emit(DRIVE, HIGH, LOW, RELEASE, op.rx_from_acc())
    for reg, name in enumerate(("temp", "config", "hyst", "crit", "minimum", "maximum")):
        eq(reg, name)
    jump("unsupported")

    label("config")
    initial(1)
    reply(0)
    label("temp")
    emit(op.word_read())
    eq(1, "first_temp")
    eq(2, "identify92")
    for family in (LM77, LM92):
        eq(family, "zero_temp")
        for phase in range(1, 5):
            eq(family + phase, f"temp_{family}_" + ("cold" if phase <= 2 else "warm"))
    jump("unsupported")
    label("first_temp")
    initial(2)
    jump("zero_temp")
    label("identify92")
    initial(LM92)
    label("zero_temp")
    reply(0x0001)

    label("crit")
    emit(op.word_read())
    eq(2, "identify77")
    jump("critical_value")
    label("identify77")
    initial(LM77)
    label("critical_value")
    reply(80 * 16)
    label("hyst")
    reply(2 * 16)
    label("maximum")
    reply(64 * 16)
    label("minimum")
    emit(op.word_read())
    for phase in range(5):
        eq(LM92 + phase, "minimum92")
    flagged("minimum77", 0xFF60, 0x00A0)
    flagged("minimum92", 0xFB00, 0x0500)
    flagged(f"temp_{LM77}_cold", 0xFFF8, 0xFFF9)
    flagged(f"temp_{LM77}_warm", 0x0008, 0x0009)
    flagged(f"temp_{LM92}_cold", 0xFFC0, 0xFFC1)
    flagged(f"temp_{LM92}_warm", 0x0040, 0x0041)

    # High byte in TX, low byte in ACC. The one-byte configuration
    # read terminates at the first controller NACK.
    label("send")
    emit(op.count(8))
    label("send_bit")
    emit(op.shift(SDA, enable=True, invert=True), HIGH, LOW)
    p.branch("loop", "send_bit")
    emit(RELEASE, HIGH)
    pin(SDA, 1, "done")
    emit(LOW, op.tx_from_acc())
    jump("send")
    label("done")
    emit(LOW)
    jump("stop")

    # The first payload bit is already in RX. Preserve the complete high
    # byte in ACC while receiving the low byte. Require the exact threshold
    # encoding for the family selected earlier, never change the family.
    label("payload")
    receive(7, "remaining")
    emit(DRIVE, op.acc_load(0), op.acc_xor_rx(), HIGH, LOW, RELEASE)
    receive(8, "second")
    eq(0xA0, "check77pos")
    eq(0x60, "check77neg")
    eq(0, "check92")
    jump("nack")
    for tag, high, flag in (("check77pos", 0, 1), ("check77neg", 255, 0)):
        label(tag)
        emit(op.rx_from_acc())
        eq(high, f"require_{LM77}_{flag}")
        jump("nack")
    label("check92")
    emit(op.rx_from_acc())
    eq(0x05, f"require_{LM92}_1")
    eq(0xFB, f"require_{LM92}_0")
    jump("nack")
    for family in (LM77, LM92):
        for flag in (0, 1):
            label(f"require_{family}_{flag}")
            emit(op.word_read())
            for phase in range(4):
                eq(family + phase, f"commit_{flag}")
            jump("nack")
    for flag in (0, 1):
        label(f"commit_{flag}")
        emit(DRIVE, op.acc_load(flag), op.word_load())
        emit(op.acc_load(1), op.rx_from_acc(), op.acc_load(0), op.word_add())
        emit(HIGH, LOW, RELEASE)
        jump("stop")
    label("unsupported")
    emit(op.trap())
    return p.finish().words
