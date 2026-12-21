# SPDX-License-Identifier: Apache-2.0
"""Engine 1 observes SDA/SCL and a host sample strobe. Its sole output is ALARM.

Each idle-bus strobe clears ALARM and advances private W to the next phase
(A B B A A B B). Ignore all traffic until the first strobe. Within a phase,
check each S addr+W ACK reg ACK Sr addr+R against the expected wire bytes.
Latch ALARM on read-address NACK, byte mismatch or wrong response length.
No shared memory, target state, or driver-specific control flow.
"""

from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import protocol_program as op
from tools.hardware_profile import WIDE

SDA, SCL, STROBE, ALARM = range(4)
HIGH, LOW = op.wait_pin(SCL, 1), op.wait_pin(SCL, 0)
IGNORE, COMMAND, MATCHED = range(3)  # ACC state after the last ACK


def program(addr: int, reg: int, a: bytes, b: bytes) -> list:
    """Assemble the same observer for any 7-bit address and 1- or 2-byte values."""
    if type(addr) is not int or not 0 <= addr <= 127:
        raise ValueError("expected a 7-bit address")
    if type(reg) is not int or not 0 <= reg <= 255:
        raise ValueError("expected a one-byte register pointer")
    if not (isinstance(a, bytes) and isinstance(b, bytes)
            and len(a) == len(b) and len(a) in (1, 2)):
        raise ValueError("expected two equal-width, 1- or 2-byte wire values")
    p = op.Assembler(WIDE, instruction_set=op.WORD_INSTRUCTION_SET)
    emit, label = p.emit, p.label

    def jump(dest):
        p.branch("jmp", dest)

    def pin(i, level, dest):
        p.branch("jpin", dest, i, level)

    def equal(value, dest):
        emit(op.skip_ne(value))
        jump(dest)

    def receive(tag, bits=8):
        emit(op.count(bits))
        label(tag)
        emit(HIGH, op.in_bit(SDA), LOW)
        p.branch("loop", tag)
        emit(HIGH)  # ninth clock

    emit(op.out(0), op.direction(1 << ALARM), op.word_clear())
    label("await_sample")
    emit(op.wait_pin(STROBE, 1))
    label("sample")
    emit(op.out(0), op.acc_load(1), op.rx_from_acc(), op.acc_load(0),
         op.word_add(), op.wait_pin(STROBE, 0))

    label("idle")
    emit(op.acc_load(IGNORE))
    label("seek")
    pin(STROBE, 1, "sample")
    pin(SDA, 1, "seek")
    pin(SCL, 0, "seek")
    label("address")
    emit(LOW)
    receive("address_bits")
    equal(2 * addr, "write")
    equal(2 * addr + 1, "read")
    jump("discard")

    label("write")
    pin(SDA, 1, "discard")
    emit(op.acc_load(COMMAND))
    jump("boundary")
    label("read")
    emit(op.rx_from_acc())
    equal(MATCHED, "check")
    label("discard")
    emit(op.acc_load(IGNORE))

    # The first high after ACK can be a payload bit or START/STOP setup.
    # Save that bit before polling. A simultaneous falling SCL and SDA
    # transition is data, so confirm SCL is still high after an SDA change.
    label("boundary")
    emit(LOW, HIGH, op.in_bit(SDA))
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
    pin(SDA, 1, "discard")
    equal(reg, "pointer")
    jump("discard")
    label("pointer")
    emit(op.rx_from_acc())
    equal(COMMAND, "matched")
    jump("discard")
    label("matched")
    emit(op.acc_load(MATCHED))
    jump("boundary")

    label("check")
    pin(SDA, 1, "alarm")  # read-address NACK
    for index, success in enumerate(("width", "last")):
        emit(LOW, op.word_read())
        for phase in (1, 4, 5):
            equal(phase, f"a{index}")
        for prefix, value in (("b", b), ("a", a)):
            label(f"{prefix}{index}")
            receive(f"{prefix}{index}_bits")
            equal(value.ljust(2, b"\x00")[index], success)
            jump("alarm")
        if index == 0:
            label("width")
            emit(op.acc_load(len(a)), op.rx_from_acc())
            equal(1, "last")
            pin(SDA, 1, "alarm")  # early controller NACK

    label("last")
    pin(SDA, 1, "discard")  # normal controller NACK on the final byte
    label("alarm")
    emit(op.out(1 << ALARM))
    jump("await_sample")
    return p.finish().words
