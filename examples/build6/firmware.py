# SPDX-License-Identifier: Apache-2.0
"""An HX711 and its checker alongside an SPI-to-UART bridge."""
from experiments.hx711_monitor.firmware import monitor_program
from experiments.hx711_timing import firmware as hx
from tools import protocol_program as asm

PROFILE = "flex-quad-512"
SAMPLE_A, SAMPLE_B = 0x923456, 0x61C387
DATA, READY = 0x101, 0x1FF
BIT_CLOCKS = 40  # 1 Mbaud, 40 MHz core


def sensor(stale_once):
    """Use the existing HX711 bit loops, with a one-shot A-for-B substitution."""
    p = asm.Assembler(PROFILE, instruction_set=asm.EDGE_INSTRUCTION_SET)
    p.emit(asm.out(1 << hx.DATA), asm.direction(1 << hx.DATA), asm.acc_load(int(stale_once)))
    for name, sample in (("a", SAMPLE_A), ("b", SAMPLE_B)):
        p.label(name)
        hx._busy(p, name + "_busy", fast=True, channel=True)
        hx._data(p, name, sample, prepared=True)
        p.branch("jmp", "select")
    p.label("select")
    hx._dout_busy(p, prepared=True)  # Pulse 25. A 26th pulse selects B.
    p.emit(asm.count(255))
    p.label("look_for_26")
    p.branch("jpin", "select_b", hx.CLOCK, 1)
    p.branch("loop", "look_for_26")
    p.branch("jmp", "a")
    p.label("select_b")
    p.emit(asm.wait_pin(hx.CLOCK, 0), asm.rx_from_acc(), asm.skip_ne(1))
    p.branch("jmp", "send_stale")
    p.branch("jmp", "b")
    p.label("send_stale")
    p.emit(asm.acc_load(0))
    p.branch("jmp", "a")
    return p.finish().words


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


def programs(stale_once=False, wrong_address=False):
    # Flipping address bit 8 tests that the upper page is distinct.
    return [
        sensor(stale_once),
        monitor_program(SAMPLE_A, SAMPLE_B).words,
        spi_target(),
        uart_forwarder(DATA ^ 0x100 if wrong_address else DATA),
    ]
