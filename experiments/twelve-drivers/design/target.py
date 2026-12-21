# SPDX-License-Identifier: Apache-2.0
"""Engine 0 I²C target for one register-based sensor per reset.

Pin 0 is open-drain SDA. Pins 1 and 2 are SCL and the idle sample strobe.
Only the selected measurement and the specified auxiliary byte pairs are
modeled. Unlisted reads and bytes after the second return zero. Writes
update only the supplied bytes of listed auxiliary registers. No pointer
auto-increment, device-specific command side effects or clock stretching.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import protocol_program as op
from tools.hardware_profile import WIDE

SDA, SCL, SAMPLE = 0, 1, 2
HIGH, LOW = op.wait_pin(SCL, 1), op.wait_pin(SCL, 0)
DRIVE, RELEASE = op.direction(1), op.direction(0)
POINTER, PAYLOAD, FIRST_AUX = 0, 1, 2


def program(addr: int, reg: int, a: bytes, b: bytes, aux: dict[int, bytes],
            clean: bool) -> list[int]:
    """Assemble a 7-bit target. Values are one or two bytes in wire order."""
    if not 0 <= addr < 128 or not 0 <= reg < 256:
        raise ValueError("expected 7-bit address and 8-bit pointer")
    if reg in aux or len(aux) > 10 or any(not 0 <= k < 256 for k in aux):
        raise ValueError("expected at most ten distinct auxiliary byte pointers")
    if len(a) != len(b) or any(len(v) not in (1, 2) for v in (a, b, *aux.values())):
        raise ValueError("expected 1–2 byte values with equal measurement widths")
    slots = {k: FIRST_AUX + 2 * i for i, k in enumerate(sorted(aux))}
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

    # W holds the sample phase. The shared SRAM starts zeroed by reset.
    # Each auxiliary byte occupies its own RX field in SRAM words 2–21.
    emit(op.out(0), RELEASE, op.word_clear())
    for k, slot in slots.items():
        for i, byte in enumerate(aux[k]):
            if byte:
                emit(op.acc_load(byte), op.rx_from_acc(), op.data_store(slot + i))

    # After an address NACK the host leaves SDA high briefly with SCL
    # still low. Qualify SCL first, then wait for STOP to release SDA.
    label("idle")
    emit(HIGH, op.wait_pin(SDA, 1))
    label("poll")
    pin(SAMPLE, 1, "advance")
    pin(SDA, 1, "poll")
    pin(SCL, 1, "start")
    jump("idle")

    label("advance")
    emit(op.acc_load(1), op.rx_from_acc(), op.acc_load(0), op.word_add(),
         op.wait_pin(SAMPLE, 0))
    jump("idle")

    label("start")
    emit(LOW)
    receive(7, "address")
    emit(HIGH, op.in_bit(SDA))
    eq(addr << 1, "write")
    eq((addr << 1) | 1, "read")
    jump("nack")

    # Choose the reply during the eighth address clock, before its ACK.
    label("read")
    emit(op.data_load(POINTER))
    eq(reg, "sample")
    for k in slots:
        eq(k, f"read{k}")
    jump("zeros")

    # Probe A, then A B B A A B B. Both images contain the same data.
    # Only three jump destinations change, all on the measurement path.
    label("sample")
    emit(op.word_read())
    eq(2, "b" if clean else "a")
    eq(3, "b")
    eq(4, "a" if clean else "flip")
    eq(6, "b" if clean else "nack")
    eq(7, "b")
    label("a")
    emit(op.load(op.reverse_byte(a[0])), op.acc_load(a[1] if len(a) == 2 else 0))
    jump("second")
    label("b")
    emit(op.load(op.reverse_byte(b[0])), op.acc_load(b[1] if len(b) == 2 else 0))
    jump("second")
    label("flip")
    emit(op.load(op.reverse_byte(a[0] ^ 0x20)), op.acc_load(a[1] if len(a) == 2 else 0))
    jump("second")
    label("zeros")
    emit(op.load(0), op.acc_load(0))
    label("second")
    emit(op.rx_from_acc())
    jump("reply")

    for k, slot in slots.items():
        label(f"read{k}")
        emit(op.data_load(slot), op.copy_rx(reverse=True), op.data_load(slot + 1))
        jump("reply")

    # TX shifts bit 0 first, so reverse each byte before shifting enables.
    # Pins stay zero throughout. Only SDA's output enable changes.
    label("reply")
    emit(LOW, DRIVE, HIGH, LOW, RELEASE)
    label("send")
    emit(op.count(8))
    label("bit")
    emit(op.shift(SDA, enable=True, invert=True), HIGH, LOW)
    p.branch("loop", "bit")
    emit(RELEASE, HIGH)
    pin(SDA, 1, "done")
    emit(LOW, op.copy_rx(reverse=True), op.acc_load(0), op.rx_from_acc())
    jump("send")

    label("nack")
    emit(LOW, RELEASE, HIGH)
    label("done")
    emit(LOW)
    jump("idle")

    label("write")
    emit(LOW, DRIVE, HIGH, LOW, RELEASE)
    receive(8, "register")
    emit(DRIVE, op.data_store(POINTER), op.acc_load(0))
    label("written")
    emit(HIGH, LOW, RELEASE)

    # After a write ACK, sample a possible first payload bit. If SDA
    # changes while SCL remains high, this is STOP or repeated START.
    # Otherwise retain the sampled bit and shift in the remaining seven.
    emit(HIGH, op.in_bit(SDA))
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
    # ACC counts accepted payload bytes, saturating at two. Select a slot
    # while ACK is low, then restore the byte before performing the store.
    emit(DRIVE, op.data_store(PAYLOAD), op.rx_from_acc())
    eq(2, "written")
    eq(1, "byte1")
    for i in (0, 1):
        label(f"byte{i}")
        emit(op.data_load(POINTER))
        for k in slots:
            eq(k, f"save{i}_{k}")
        jump(f"next{i}")
        for k, slot in slots.items():
            label(f"save{i}_{k}")
            emit(op.data_load(PAYLOAD), op.data_store(slot + i))
            jump(f"next{i}")
        label(f"next{i}")
        emit(op.acc_load(i + 1))
        jump("written")

    return p.finish().words
