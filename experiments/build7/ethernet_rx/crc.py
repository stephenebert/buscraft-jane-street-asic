# SPDX-License-Identifier: Apache-2.0
"""Build 7 engine 1. Check a 64-byte received frame, including its wire FCS."""

from experiments.build7.census.interface import new, op


READY, SERIAL, VALID, DONE = range(4)  # Route FED1: UIO1, UIO5, UIO6, UIO7.
LENGTH = 64
STATE = 192
INDEX = STATE + 4
POLYNOMIAL = 0xEDB88320
RESIDUE = 0xDEBB20E3  # Reflected state after a correct FCS, before final inversion.


def step(p, polynomial):
    """Shift the four little-endian CRC bytes right, starting at the high end."""
    p.emit(op.set_pin(SERIAL, 0))
    for i in reversed(range(4)):
        # Each SRAM word holds the same byte in both halves. Shift the
        # previous byte's bit 0 into RX, then send this one's original bit 0.
        p.emit(op.data_load(STATE + i), op.copy_rx(), op.in_bit(SERIAL, right=True))
        if i:
            p.emit(op.shift(SERIAL))
        p.emit(op.acc_load((polynomial >> (8 * i)) & 255), op.acc_xor_rx())
        p.emit(op.rx_from_acc(), op.data_store(STATE + i))


def build():
    """Return an assembled image. Hold READY through DONE, then lower it to rearm."""
    p = new()
    p.emit(op.out(0), op.direction(0b1110), op.wait_pin(READY, 0))
    p.label("armed")
    p.emit(op.wait_pin(READY, 1), op.word_ones(), op.word_read())
    for i in range(4):
        p.emit(op.data_store(STATE + i))
    p.emit(op.word_clear(), op.word_read())

    # The ISA has only immediate SRAM addresses. Dispatch by index so that
    # checking the frame neither modifies it nor requires a second copy.
    p.label("dispatch")
    p.emit(op.data_store(INDEX))
    for i in range(LENGTH):
        p.emit(op.skip_ne(i))
        p.branch("jmp", f"byte_{i}")
    p.branch("jmp", "compare")
    for i in range(LENGTH):
        p.label(f"byte_{i}")
        p.emit(op.data_load(i))
        p.branch("jmp", "ingest")

    p.label("ingest")
    p.emit(op.copy_rx(), op.data_load(STATE), op.set_pin(VALID, 1))
    # Expose the real input to the CRC on UIO5. While DONE is low, UIO6
    # frames each LSB-first byte. The synchronized pin feeds the XOR itself.
    for _ in range(8):
        p.emit(op.shift(SERIAL), op.wait(1), op.in_bit(SERIAL, right=True))
    p.emit(op.set_pin(VALID, 0), op.acc_xor_rx(), op.rx_from_acc())
    p.emit(op.data_store(STATE), op.count(8))

    p.label("bit")
    p.emit(op.copy_rx(), op.shift(SERIAL), op.wait(1))
    p.branch("jpin", "feedback", SERIAL, 1)
    step(p, 0)
    p.branch("jmp", "next_bit")
    p.label("feedback")
    step(p, POLYNOMIAL)
    p.label("next_bit")
    p.branch("loop", "bit")
    p.emit(op.data_load(INDEX), op.acc_load(1), op.acc_add_rx(), op.rx_from_acc())
    p.branch("jmp", "dispatch")

    p.label("compare")
    for i in range(4):
        p.emit(op.data_load(STATE + i), op.skip_ne((RESIDUE >> (8 * i)) & 255))
        p.branch("jmp", f"match_{i}")
        p.branch("jmp", "bad")
        p.label(f"match_{i}")
    p.emit(op.out((1 << DONE) | (1 << VALID)))
    p.branch("jmp", "hold")
    p.label("bad")
    p.emit(op.out(1 << DONE))
    p.label("hold")
    p.emit(op.wait_pin(READY, 0), op.out(0))
    p.branch("jmp", "armed")
    return p.finish().words
