# SPDX-License-Identifier: Apache-2.0
"""One volatile 512-byte sector on the four-engine submission."""

from tools import protocol_program as p
from tools.hardware_profile import WIDE

MOSI, MISO, SCK, CS = range(4)
# Shared SRAM: words 0..255 contain the sector, high byte first.
MID, TAIL, GO1, GO2, ARM, CHECK, TEMP = range(256, 263)


def program():
    return p.Assembler(WIDE, instruction_set=p.WORD_INSTRUCTION_SET)


def flag(a, address, value):
    a.emit(p.acc_load(value), p.rx_from_acc(), p.data_store(address))


def shifter(offset, tail, go):
    """Move half the sector one word toward the head on every request."""
    a = program()
    a.label("idle")
    a.emit(p.data_load(go), p.skip_ne(0))
    a.branch("jmp", "idle")
    for i in range(offset, offset + 127):
        a.emit(p.data_load(i + 1), p.data_store(i))
    a.emit(p.data_load(tail), p.data_store(offset + 127))
    flag(a, go, 0)
    a.branch("jmp", "idle")
    return a.finish().words


def checksum():
    """Compute the read CRC from MISO on the fly, with UIO4 as one feedback bit."""
    a = program()
    feedback = 0  # logical pin 0 maps to physical pad 4
    a.emit(p.out(0), p.direction(1))
    a.label("idle")
    a.emit(p.data_load(ARM), p.skip_ne(0))
    a.branch("jmp", "idle")
    flag(a, ARM, 0)
    a.emit(p.word_clear())
    a.label("next")
    # Expose the old MSB while doubling W. The built-in A001 CRC is for Modbus.
    a.emit(
        p.word_read(),
        p.rx_from_acc(),
        p.copy_rx(reverse=True),
        p.shift(feedback),
        p.word_read(),
        p.word_add(),
    )
    a.label("low")
    a.branch("jpin", "idle", CS, 1)
    a.branch("jpin", "low", SCK, 1)
    a.label("high")
    a.branch("jpin", "idle", CS, 1)
    a.branch("jpin", "high", SCK, 0)
    a.branch("jpin", "one", MISO, 1)
    a.branch("jpin", "publish", feedback, 0)
    a.branch("jmp", "xor")
    a.label("one")
    a.branch("jpin", "publish", feedback, 1)
    a.label("xor")
    # W ^= 1021. Save the low byte, then form the high byte with a zero
    # low half (CS is low throughout the block) and add the saved byte.
    a.emit(
        p.word_read(),
        p.acc_load(0x21),
        p.acc_xor_rx(),
        p.rx_from_acc(),
        p.acc_load(0),
        p.data_store(TEMP),
        p.word_read(),
        p.rx_from_acc(),
        p.acc_load(0x10),
        p.acc_xor_rx(),
        *([p.in_bit(CS)] * 8),
        p.word_load(),
        p.data_load(TEMP),
        p.word_add(),
    )
    a.label("publish")
    a.emit(p.word_read(), p.data_store(CHECK))
    a.branch("jmp", "next")
    return a.finish().words


def card():
    a = program()

    def equal(value, name):
        a.emit(p.skip_ne(value))
        a.branch("jmp", name)

    def receive():
        for _ in range(8):
            a.emit(p.wait_pin(SCK, 1), p.in_bit(MOSI), p.wait_pin(SCK, 0))

    def send():
        for _ in range(8):
            a.emit(p.shift(MISO), p.wait_pin(SCK, 1), p.wait_pin(SCK, 0))

    def fixed(*values):
        for value in values:
            a.emit(p.load(int(f"{value:08b}"[::-1], 2)), p.count(8))
            name = f"fixed_{len(a.words)}"
            a.label(name)
            a.emit(p.shift(MISO), p.wait_pin(SCK, 1), p.wait_pin(SCK, 0))
            a.branch("loop", name)

    def take():
        name = f"take_{len(a.words)}"
        a.emit(p.count(8))
        a.label(name)
        a.emit(p.wait_pin(SCK, 1), p.in_bit(MOSI), p.wait_pin(SCK, 0))
        a.branch("loop", name)

    def push():
        # ACC:RX is the incoming word, or the old head on a read.
        a.emit(p.data_store(TAIL), p.data_load(128), p.data_store(MID))
        flag(a, GO1, 1)
        flag(a, GO2, 1)

    a.label("idle")
    a.emit(p.direction(0), p.out(2), p.wait_pin(CS, 1), p.wait_pin(CS, 0))
    take()
    equal(0x51, "address")
    equal(0x58, "address")
    a.branch("jmp", "idle")
    a.label("address")
    a.emit(p.acc_load(0), p.acc_xor_rx())  # keep the command in ACC
    for byte in (0, 0, 0, 7):
        take()
        name = f"ok_{len(a.words)}"
        equal(byte, name)
        a.emit(p.acc_load(0))
        a.label(name)
    take()  # packet CRC byte, ignored in SPI CRC-off mode
    a.emit(p.direction(2))
    fixed(0xFF)
    a.emit(p.rx_from_acc())
    equal(0x51, "read")
    equal(0x58, "write")
    fixed(0x20)  # outside our single address
    a.branch("jmp", "idle")

    a.label("write")
    fixed(0)
    a.emit(p.set_pin(MISO, 1))
    a.label("token")
    take()
    equal(0xFF, "token")
    equal(0xFE, "payload")
    a.branch("jmp", "idle")
    a.label("payload")
    a.emit(p.count(128))
    a.label("put")
    for _ in range(2):
        receive()
        a.emit(p.acc_load(0), p.acc_xor_rx())
        receive()
        push()
    a.branch("loop", "put")
    take()
    take()  # consume both CRC bytes, including when they are dummy bytes
    fixed(0x05, 0, 0, 0xFF)
    a.branch("jmp", "idle")

    a.label("read")
    fixed(0, 0xFF, 0xFE)
    flag(a, ARM, 1)
    a.emit(p.count(128))
    a.label("get")
    for _ in range(2):
        a.emit(p.data_load(0), p.rx_from_acc(), p.copy_rx(reverse=True))
        send()
        a.emit(p.data_load(0), p.copy_rx(reverse=True))
        push()
        send()
    a.branch("loop", "get")
    # Fetch both halves before clocking out the first CRC bit.
    a.emit(p.data_load(CHECK), p.word_load(), p.rx_from_acc(), p.copy_rx(reverse=True))
    fixed_loop = "crc_high"
    a.emit(p.count(8))
    a.label(fixed_loop)
    a.emit(p.shift(MISO), p.wait_pin(SCK, 1), p.wait_pin(SCK, 0))
    a.branch("loop", fixed_loop)
    a.emit(p.word_read(), p.copy_rx(reverse=True), p.count(8))
    a.label("crc_low")
    a.emit(p.shift(MISO), p.wait_pin(SCK, 1), p.wait_pin(SCK, 0))
    a.branch("loop", "crc_low")
    a.branch("jmp", "idle")
    return a.finish().words


def images():
    return card(), shifter(0, MID, GO1), shifter(128, TAIL, GO2), checksum()
