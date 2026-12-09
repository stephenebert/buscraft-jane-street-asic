# SPDX-License-Identifier: Apache-2.0
"""Original bridge for reproducing the early-request failure on page 21 only."""
from examples.build7.bridge.firmware import BIT_CLOCKS, DATA, PROFILE, READY
from tools import protocol_program as asm


def spi_target():
    """Receive MSB first. Return the CRC and publish {CRC, byte} to UART."""
    mosi, miso, sck, cs = range(4)
    p = asm.Assembler(PROFILE, instruction_set=asm.SHARED_INSTRUCTION_SET)
    p.label("empty")
    p.emit(asm.data_load(READY), asm.skip_ne(0))
    p.branch("jmp", "listen")
    p.branch("jmp", "empty")
    p.label("listen")
    p.emit(asm.wait_pin(cs, 0), asm.out(0), asm.direction(1 << miso), asm.count(8))
    p.label("receive")
    p.emit(asm.wait_pin(sck, 1), asm.in_bit(mosi), asm.wait_pin(sck, 0))
    p.branch("loop", "receive")
    p.emit(asm.acc_load(0), asm.acc_xor_rx())
    for _ in range(8):
        p.emit(asm.crc_msb(0x07))
    # Publish the payload before its ready flag. Retain the reply in TX.
    p.emit(asm.data_store(DATA), asm.rx_from_acc(), asm.copy_rx(reverse=True))
    p.emit(asm.acc_load(1), asm.rx_from_acc(), asm.data_store(READY), asm.count(8))
    p.label("reply")
    p.emit(asm.shift(miso), asm.wait_pin(sck, 1), asm.wait_pin(sck, 0))
    p.branch("loop", "reply")
    p.emit(asm.wait_pin(cs, 1), asm.direction(0))
    p.branch("jmp", "empty")
    return p.finish().words


def uart_forwarder(address):
    """Consume both bytes of the shared word before releasing the mailbox."""
    tx = 0
    p = asm.Assembler(PROFILE, instruction_set=asm.SHARED_INSTRUCTION_SET)
    p.emit(asm.out(1), asm.direction(1))
    p.label("poll")
    p.emit(asm.data_load(READY), asm.skip_ne(1))
    p.branch("jmp", "read")
    p.branch("jmp", "poll")
    p.label("read")
    p.emit(asm.data_load(address))
    for label, transfer in (("byte", asm.copy_rx()), ("crc", asm.tx_from_acc())):
        p.emit(transfer, asm.count(8), asm.set_pin(tx, 0), asm.wait(BIT_CLOCKS - 2))
        p.label(label)
        p.emit(asm.shift(tx), asm.wait(BIT_CLOCKS - 3))
        p.branch("loop", label)
        p.emit(asm.set_pin(tx, 1), asm.wait(BIT_CLOCKS - 2))
    p.emit(asm.acc_load(0), asm.rx_from_acc(), asm.data_store(READY))
    p.branch("jmp", "poll")
    return p.finish().words
