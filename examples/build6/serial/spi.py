# SPDX-License-Identifier: Apache-2.0
"""Two mode-0 target images for the 40 MHz four-engine design.

Pins on the first engine are MOSI, MISO, SCLK and active-low CS in that order.
Each mode-0 selection sends one MSB-first request, then clocks one MSB-first
response with no interbyte pause. The watchdog is in 256-clock units.
"""
from tools.hardware_profile import QUAD
from tools.protocol_program import (
    Assembler, EDGE_INSTRUCTION_SET, BYTE_INSTRUCTION_SET, acc_load, acc_add_rx,
    acc_xor_rx, crc_lsb, count, direction, edge_shift, in_bit, limit, out,
    copy_rx, rx_from_acc, set_pin, shift, skip_ne, tx_from_acc, wait_pin,
)

MOSI, MISO, SCLK, CS = range(4)
DRIVE_MISO = 1 << MISO


def increment():
    """Prepare the high bit before the byte-wide add. Retain the other seven."""
    p = Assembler(QUAD, instruction_set=EDGE_INSTRUCTION_SET)
    p.label("idle")
    p.emit(direction(0), out(0), wait_pin(CS, 1), wait_pin(CS, 0),
           acc_load(0), rx_from_acc(), acc_load(1), direction(DRIVE_MISO))

    # Save x[7] as TX bit zero. Only x[6:1]==111111 can propagate the
    # carry from x[0] all the way into it. RX starts clear at each frame.
    p.emit(wait_pin(SCLK, 1), in_bit(MOSI), copy_rx(), wait_pin(SCLK, 0))
    for _ in range(5):
        p.emit(wait_pin(SCLK, 1), in_bit(MOSI), wait_pin(SCLK, 0))
    p.emit(wait_pin(SCLK, 1), in_bit(MOSI))
    for prefix in (0x3f, 0x7f):
        p.emit(skip_ne(prefix))
        p.branch("jmp", "possible_carry")

    # Each path drives the first bit soon enough for the next host
    # sampling edge. Compute all eight bits to obtain the remaining seven.
    def launch(invert):
        p.emit(shift(MISO, invert=invert), wait_pin(SCLK, 0), acc_add_rx(),
               rx_from_acc(), copy_rx(reverse=True))
        # Discard the duplicate high bit. MOSI is input-only throughout.
        p.emit(shift(MOSI), edge_shift(SCLK, 0, MISO))
        p.branch("jmp", "rest")

    p.emit(wait_pin(SCLK, 0), wait_pin(SCLK, 1), in_bit(MOSI))
    launch(False)
    p.label("possible_carry")
    p.emit(wait_pin(SCLK, 0), wait_pin(SCLK, 1), in_bit(MOSI))
    p.branch("jpin", "carry", MOSI, 1)
    launch(False)
    p.label("carry")
    launch(True)
    p.label("rest")
    for _ in range(6):
        p.emit(edge_shift(SCLK, 0, MISO))
    p.emit(wait_pin(SCLK, 1), wait_pin(SCLK, 0), wait_pin(CS, 1))
    p.branch("jmp", "idle")
    return p.finish()


def crc8():
    """Single-byte CRC-8/SMBus with CS polling and a per-selection limit."""
    p = Assembler(QUAD, instruction_set=BYTE_INSTRUCTION_SET)

    def check_cs():
        p.branch("jpin", "release", CS, 1)

    def wait_level(label, level):
        # A two-clock polling loop. Matching the target level falls through.
        p.label(label)
        check_cs()
        p.branch("jpin", label, SCLK, 1 - level)

    p.label("release")
    p.emit(direction(0), out(0), limit(0), wait_pin(CS, 1),
           wait_pin(CS, 0), limit(2048), acc_load(1), rx_from_acc(),
           acc_load(0), count(7), direction(DRIVE_MISO))
    # RX holds 1. When the next MSB-first wire bit is high, XOR that
    # constant into the low bit of the reflected CRC state before stepping.
    # Reflecting the SMBus polynomial 0x07 gives 0xe0. The final state
    # is already in the low-bit-first order required by the transmitter.
    for bit in range(8):
        wait_level(f"low_{bit}", 0)
        wait_level(f"high_{bit}", 1)
        p.branch("jpin", f"step_{bit}", MOSI, 0)
        p.emit(acc_xor_rx())
        p.label(f"step_{bit}")
        p.emit(crc_lsb(0xe0))
    p.emit(tx_from_acc())
    wait_level("first_low", 0)
    check_cs()
    p.emit(shift(MISO))
    wait_level("first_high", 1)
    wait_level("next_low", 0)
    check_cs()
    p.emit(shift(MISO))
    wait_level("next_high", 1)
    p.branch("loop", "next_low")
    wait_level("last_low", 0)
    p.emit(set_pin(MISO, 0, enable=True), wait_pin(CS, 1))
    p.branch("jmp", "release")
    return p.finish()
