# SPDX-License-Identifier: Apache-2.0
"""One SDA/SCL target for six Linux hwmon workloads, one guest per reset.

The only inputs are I2C. The target recognizes these drivers' register
sequences, not arbitrary accesses to six fully implemented devices.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import protocol_program as op
from tools.hardware_profile import WIDE

SDA, SCL = 0, 1
CURRENT, PREVIOUS, CONFIG_WRITTEN = range(3)  # reset-cleared shared SRAM
HIGH, LOW = op.wait_pin(SCL, 1), op.wait_pin(SCL, 0)
DRIVE, RELEASE = op.direction(1), op.direction(0)


def program(clean=False):
    """Return engine 0 words. The clean image changes only the eighth-read jump."""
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

    # Address selection begins during the eighth SCL high interval. All
    # outputs are low, so enabling SDA asserts it and disabling releases it.
    emit(op.out(0), RELEASE, op.word_clear())
    label("idle")
    emit(op.wait_pin(SDA, 1), HIGH, op.wait_pin(SDA, 0))
    pin(SCL, 0, "idle")
    label("start")
    emit(LOW)
    receive(7, "address")
    emit(HIGH, op.in_bit(SDA))
    registers = {0x4C: 0x00, 0x2C: 0x26, 0x19: 0x10}  # LM63, ADM1025, LM95241
    for addr in (0x48, *registers):
        eq(2 * addr, "write")
        eq(2 * addr + 1, f"read{addr:02x}")
    jump("nack")

    for addr, reg in registers.items():
        label(f"read{addr:02x}")
        emit(op.data_load(CURRENT))
        eq(reg, "normal")
        jump("aux")

    label("read48")
    emit(op.data_load(CURRENT))
    eq(0xAA, "normal")  # DS1621
    eq(0x00, "which")
    jump("aux")

    label("which")
    # AD7414 writes configuration data to 01 during setup. LM77 only
    # reads it. LM77 reads 00 again for alarms after 02. A driver that
    # aborts at the NACK omits that suffix, so its next 00 still counts.
    emit(op.data_load(CONFIG_WRITTEN))
    eq(1, "normal")
    emit(op.data_load(PREVIOUS))
    eq(0x02, "aux")
    emit(op.load(op.reverse_byte(0x02)))  # LM77, 32 C
    jump("measurement")

    label("normal")
    emit(op.load(op.reverse_byte(0x1C)))  # 28 C
    label("measurement")
    # Saturate W at 9 so even long runs cannot repeat the fault on wrap.
    emit(op.word_read())
    eq(9, "reply")
    emit(op.acc_load(1), op.rx_from_acc(), op.acc_load(0), op.word_add(), op.word_read())
    eq(8, "reply" if clean else "nack")
    label("reply")
    emit(LOW, DRIVE, HIGH, LOW, RELEASE)
    # The controller ACK determines how many more bytes to send.
    label("send")
    emit(op.count(8))
    label("bit")
    emit(op.shift(SDA, enable=True, invert=True), HIGH, LOW)
    p.branch("loop", "bit")
    emit(RELEASE, HIGH)
    pin(SDA, 1, "done")
    emit(LOW, op.load(0))
    jump("send")

    label("aux")
    emit(op.load(0))
    jump("reply")
    label("nack")
    emit(LOW, RELEASE, HIGH)
    label("done")
    emit(LOW)
    jump("idle")

    label("write")
    emit(LOW, DRIVE, HIGH, LOW, RELEASE)
    emit(op.data_load(CURRENT), op.data_store(PREVIOUS))
    receive(8, "register")
    emit(DRIVE, op.data_store(CURRENT))
    label("written")
    emit(HIGH, LOW, RELEASE)

    # As in experiments/which-sensor/firmware.py, classify the first
    # high interval after a write ACK by watching both pins. SDA changing
    # while SCL stays high indicates STOP or repeated START. Otherwise the
    # falling SCL edge completes the first bit of another payload byte.
    emit(HIGH)
    pin(SDA, 1, "one")
    for level, tag, dest in ((0, "zero", "idle"), (1, "one", "start")):
        label(tag)
        pin(SCL, 0, "payload")
        pin(SDA, 1 - level, tag + "change")
        jump(tag)
        label(tag + "change")
        pin(SCL, 1, dest)
        jump("payload")

    label("payload")
    receive(7, "remaining")
    emit(DRIVE, op.data_load(CURRENT), op.skip_ne(1), op.data_store(CONFIG_WRITTEN))
    jump("written")
    return p.finish().words
