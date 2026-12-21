# SPDX-License-Identifier: Apache-2.0
"""Buscraft engine 1. Observe a combined I²C read and the next command.

Only local pins 0 (SDA) and 1 (SCL) are sampled. Outputs [3:2] are 00
until a read-address NACK, then 11 unless the next command distinguishes
stock (01) from patched (10) in this driver panel. Remember the most
recent other pointer sent to 0x48, in engine 1's private W. No shared RAM.
"""

from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import protocol_program as op
from tools.hardware_profile import WIDE

SDA, SCL = 0, 1
HIGH, LOW = op.wait_pin(SCL, 1), op.wait_pin(SCL, 0)
WRITE, READ = 0x90, 0x91  # 7-bit address 0x48 plus R/W


def program():
    p = op.Assembler(WIDE, instruction_set=op.WORD_INSTRUCTION_SET)
    emit, label = p.emit, p.label

    def jump(dest):
        p.branch("jmp", dest)

    def pin(i, level, dest):
        p.branch("jpin", dest, i, level)

    def equal(value, dest):
        emit(op.skip_ne(value))
        jump(dest)

    def start(tag):
        label(tag)
        emit(op.wait_pin(SDA, 1), HIGH, op.wait_pin(SDA, 0))
        pin(SCL, 0, tag)

    def receive(tag, bits=8):
        emit(op.count(bits))
        label(tag)
        emit(HIGH, op.in_bit(SDA), LOW)
        p.branch("loop", tag)

    emit(op.out(0), op.direction(0b1100), op.word_clear())
    label("idle")
    emit(op.acc_load(0xFF))  # no qualifying register pointer
    start("seek")
    label("address")
    emit(LOW)
    receive("address_bits", 7)
    emit(HIGH, op.in_bit(SDA))
    pin(SDA, 1, "read")
    emit(LOW, HIGH)
    pin(SDA, 1, "discard")
    equal(WRITE, "command")
    jump("discard")

    label("command")
    emit(LOW)
    receive("command_bits")
    emit(HIGH)
    pin(SDA, 1, "discard")
    # Remember the most recent acknowledged non-temperature pointer.
    # LM77's earlier 02 is absent in the repeated-00 drivers.
    equal(0x00, "preserve")
    equal(0xAA, "preserve")
    emit(op.word_load())
    label("preserve")
    emit(op.acc_load(0), op.acc_xor_rx(), LOW)  # preserve across repeated START
    jump("boundary")

    label("read")
    emit(LOW, HIGH)
    pin(SDA, 1, "nack")  # ninth clock of the read address only
    label("discard")
    emit(LOW, op.acc_load(0xFF))

    # The first high after an ACK can be a data bit or START/STOP setup.
    # A simultaneous falling SCL and SDA change is data, not a START.
    label("boundary")
    emit(HIGH)
    pin(SDA, 1, "one")
    for level, tag, dest in ((0, "zero", "idle"), (1, "one", "address")):
        label(tag)
        pin(SCL, 0, "payload")
        pin(SDA, 1 - level, tag + "_change")
        jump(tag)
        label(tag + "_change")
        pin(SCL, 1, dest)
        jump("payload")
    label("payload")
    receive("remaining", 7)
    emit(HIGH)  # ignore the ACK or controller's ordinary final data NACK
    jump("discard")

    label("nack")
    emit(op.out(0b1100))
    equal(READ, "look_ahead")
    jump("hold")
    label("look_ahead")
    emit(LOW)
    start("next_start")
    emit(LOW)
    receive("next_address")
    emit(HIGH)
    pin(SDA, 1, "hold")
    equal(WRITE, "next")
    jump("hold")
    label("next")
    emit(LOW)
    receive("next_bits")
    emit(HIGH)
    pin(SDA, 1, "hold")

    # Match exactly one successor, then freeze even if it was inconclusive.
    # AD7414 also reads 0x00 at 0x48 but continues with 0x02.
    cases = (
        (0xAA, 0xA2, "stock"), (0xAA, 0xAC, "patched"),  # DS1621
        (0x00, 0x03, "stock"), (0x00, 0x00, "patched"),  # LM77
    )
    for _, after, _ in cases:
        equal(after, f"check_{after}")
    jump("hold")
    for before, after, verdict in cases:
        label(f"check_{after}")
        emit(op.rx_from_acc())
        equal(before, f"history_{after}")
        jump("hold")
        label(f"history_{after}")
        emit(op.word_read())
        equal(0xAC if before == 0xAA else 0x02, verdict)
        jump("hold")
    label("stock")
    emit(op.out(0b0100))
    jump("hold")
    label("patched")
    emit(op.out(0b1000))
    label("hold")
    jump("hold")  # HALT would release the verdict pins
    return p.finish().words
