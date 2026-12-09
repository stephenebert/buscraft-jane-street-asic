# SPDX-License-Identifier: Apache-2.0
"""One-engine Modbus RTU read. No host updates once armed."""
from tools import protocol_program as asm
from tools.hardware_profile import WIDE

RX, TX = 0, 1
BAUD = 19_200
SELECT, RESPONSE, COUNTER, FIELD = 0x100, 0x101, 0x102, 0x103


def image(clock_hz):
    """Build the 8N2 image. Each byte takes its timing from its own start."""
    period = round(clock_hz / BAUD)
    p = asm.Assembler(WIDE, instruction_set=asm.WORD_INSTRUCTION_SET)

    def jump(target):
        p.branch("jmp", target)

    def match(value, target):
        p.emit(asm.skip_ne(value))
        jump(target)

    def require(value, label):
        match(value, label)
        jump("guard")
        p.label(label)

    def pair(value):
        p.emit(asm.acc_load(value & 255), asm.rx_from_acc(), asm.acc_load(value >> 8))

    def observe(label, bits, if_low):
        # The polling interval includes JPIN, the wait instruction and LOOP.
        interval = round(period * bits / 255)
        p.emit(asm.count(255))
        p.label(label)
        p.branch("jpin", if_low, RX, 0)
        p.emit(asm.wait(interval - 3))
        p.branch("loop", label)

    def transmit(label):
        # TX already contains this byte, least significant bit first.
        p.emit(asm.count(8), asm.set_pin(TX, 0), asm.wait(period - 2))
        p.label(label)
        p.emit(asm.shift(TX), asm.wait(period - 3))
        p.branch("loop", label)
        p.emit(asm.set_pin(TX, 1), asm.wait(period - 2), asm.wait(period - 1))

    p.emit(asm.out(1 << TX), asm.direction(1 << TX))
    pair(0x00FE)
    p.emit(asm.data_store(COUNTER))
    p.label("guard")
    observe("silence", 40, "guard")
    jump("listen")
    p.label("truncated")
    # Already saw 16 idle bit periods. Discard a late trailer and its tail.
    observe("remaining_gap", 24, "guard")
    p.label("listen")
    # ACC tracks the field as a one-hot bit. The word accumulator can keep
    # the CRC live while ACC selects how to interpret a completed character.
    p.emit(asm.word_ones(), asm.acc_load(1), asm.wait_pin(RX, 0))
    p.label("start")
    p.emit(asm.wait(period // 2 - 2))
    p.branch("jpin", "guard", RX, 1)
    p.emit(asm.count(8), asm.wait(period - 3))
    p.label("sample")
    p.emit(asm.in_bit(RX, right=True), asm.wait(period - 3))
    p.branch("loop", "sample")
    p.branch("jpin", "guard", RX, 0)  # first stop
    p.emit(asm.wait(period - 2))
    p.branch("jpin", "guard", RX, 0)  # second stop

    # Save {index, byte} before using RX for the field dispatch.
    fields = (("unit", 0x11), ("function", 3), ("address_hi", 1),
              ("address_lo", None), ("quantity_hi", 0), ("quantity_lo", 1))
    p.emit(asm.word_crc16(), asm.data_store(FIELD), asm.rx_from_acc())
    for i, (name, _) in enumerate(fields):
        match(1 << i, name)
    match(0x40, "advance")  # CRC low byte
    jump("verify")          # CRC high byte

    for name, expected in fields:
        p.label(name)
        p.emit(asm.data_load(FIELD))
        if expected is None:
            p.emit(asm.data_store(SELECT))
            jump("advance")
        else:
            match(expected, "advance")
            jump("guard")
    p.label("advance")
    p.emit(asm.crc_msb(0))  # Shift the one-hot index by one, no feedback.
    # A missing trailer must not consume the following frame. Finish the
    # idle guard after timeout, or start sampling from the next falling edge.
    observe("next_character", 16, "start")
    jump("truncated")

    p.label("verify")
    p.emit(asm.word_read())
    require(0, "low_zero")
    p.emit(asm.rx_from_acc())
    require(0, "high_zero")
    # Extra bytes invalidate the frame even if they preserve a zero residue.
    observe("end_of_frame", 40, "guard")
    p.emit(asm.data_load(SELECT))
    match(0x20, "fixed_a")
    match(0x21, "fixed_b")
    match(0x23, "increment")
    jump("listen")

    p.label("fixed_a")
    pair(0xA53C)
    jump("publish")
    p.label("fixed_b")
    pair(0x96E1)
    jump("publish")
    p.label("increment")
    p.emit(asm.data_load(COUNTER), asm.word_load())
    pair(1)
    p.emit(asm.word_add(), asm.word_read(), asm.data_store(COUNTER))
    p.label("publish")
    p.emit(asm.data_store(RESPONSE), asm.word_ones())
    for i, byte in enumerate((0x11, 3, 2)):
        p.emit(asm.acc_load(byte), asm.rx_from_acc(), asm.word_crc16(), asm.copy_rx())
        transmit("header_" + str(i))
    for high in (True, False):
        p.emit(asm.data_load(RESPONSE))
        if high:
            p.emit(asm.rx_from_acc())
        p.emit(asm.word_crc16(), asm.copy_rx())
        transmit("data_hi" if high else "data_lo")
    # Modbus sends the CRC low byte first, opposite the register byte order.
    p.emit(asm.word_read(), asm.copy_rx())
    transmit("crc_first")
    p.emit(asm.tx_from_acc())
    transmit("crc_second")
    jump("listen")
    return p.finish()
