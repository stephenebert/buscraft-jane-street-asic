# SPDX-License-Identifier: Apache-2.0
"""I2C target at 0x32 for the two-byte write, repeated START, CRC read."""

from tools import protocol_program as p


def assemble():
    a = p.Assembler("flex-quad-wide-v1", instruction_set=p.WORD_INSTRUCTION_SET)
    scl, sda = 0, 1
    high, low = p.wait_pin(scl, 1), p.wait_pin(scl, 0)

    def receive(name):
        # Enter during the first low phase, leave after the eighth falling edge.
        a.emit(p.count(8))
        a.label(name)
        a.emit(high, p.in_bit(sda), low)
        a.branch("loop", name)

    def ack():
        a.emit(p.direction(1 << sda), high, low, p.direction(0))

    # SDA always has a zero data latch. Only its output enable changes.
    a.emit(p.out(0))
    a.label("idle")
    a.emit(high, p.wait_pin(sda, 1), p.wait_pin(sda, 0), low)
    receive("write_address")
    a.emit(p.skip_ne(0x32 << 1))
    a.branch("jmp", "write")
    a.branch("jmp", "nack")

    a.label("write")
    ack()
    a.emit(p.acc_load(0))
    for name in ("x", "y"):
        receive(name)
        ack()
        a.emit(p.acc_xor_rx(), p.count(8))
        a.label("crc_" + name)
        a.emit(p.crc_msb(0x07))
        a.branch("loop", "crc_" + name)

    # A repeated START holds SDA low while SCL is still high.
    a.emit(high, p.wait_pin(sda, 0), low)
    receive("read_address")
    a.emit(p.skip_ne((0x32 << 1) | 1))
    a.branch("jmp", "read")
    a.branch("jmp", "nack")

    # Keep the address ACK until the first CRC bit takes over SDA.
    a.label("read")
    a.emit(p.direction(1 << sda), high, p.rx_from_acc(), p.copy_rx(reverse=True),
           p.count(8), low)
    a.label("reply")
    a.emit(p.shift(sda, enable=True, invert=True), high, low)
    a.branch("loop", "reply")
    a.emit(p.direction(0))

    # A rejected address and the last reply both have a released ninth
    # clock. Wait for STOP (SDA high with SCL high) before the next START.
    a.label("nack")
    a.emit(high, low)
    a.branch("jmp", "idle")
    return a.finish().words
