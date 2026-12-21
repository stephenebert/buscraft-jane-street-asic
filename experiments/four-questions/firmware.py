# SPDX-License-Identifier: Apache-2.0
"""Four questions and one possible bad bit. The assembler never sees the wiring."""

from tools import protocol_program as p
from tools.hardware_profile import WIDE

# The two ports use the same logical numbering, on UIO0..3 and UIO4..7.
MOSI, MISO, SCK, CS = range(4)
SDA, SCL = MISO, SCK
PROBES = (0x00, 0xAA, 0xCC, 0xF0)

# Shared 16-bit words. Values referenced by skip_ne are in the low byte.
RAW, PARITY, SIGNATURE, INPUT, OUTPUT, START, READY = 0, 4, 8, 16, 32, 40, 42


def new():
    return p.Assembler(WIDE, instruction_set=p.WORD_INSTRUCTION_SET)


def store(a, address, value):
    a.emit(p.acc_load(value), p.rx_from_acc(), p.data_store(address))


def wait_for(a, address, value):
    top = len(a.words)
    a.emit(p.data_load(address), p.skip_ne(value), p.jump(top + 4, WIDE), p.jump(top, WIDE))


def learner():
    a = new()
    a.emit(p.out(1 << CS), p.direction(0b1101), p.wait(24))

    def ask(row, retry):
        # SPI mode 0. One byte out, one byte back. Keep SCK low between bytes.
        tag = f"{'retry' if retry else 'probe'}{row}"
        rev = int(f"{PROBES[row]:08b}"[::-1], 2)
        a.emit(p.load(rev), p.count(8), p.set_pin(CS, 0))
        a.label(tag)
        a.emit(p.shift(MOSI), p.wait(22), p.set_pin(SCK, 1), p.wait(24), p.set_pin(SCK, 0))
        a.branch("loop", tag)
        a.emit(p.set_pin(MOSI, 0), p.count(8))
        a.label(tag + "_read")
        a.emit(
            p.wait(22),
            p.set_pin(SCK, 1),
            p.wait(8),
            p.in_bit(MISO),
            p.wait(13),
            p.set_pin(SCK, 0),
        )
        a.branch("loop", tag + "_read")
        a.emit(p.wait(23), p.set_pin(CS, 1), p.data_store(RAW + row), p.wait(24))
        if not retry:
            # XOR the departing MSB back into bit 7. After seven shifts
            # bit 7 holds parity, bits 0..6 are zero.
            a.emit(
                p.acc_load(0),
                p.acc_xor_rx(),
                *[p.crc_msb(128)] * 7,
                p.rx_from_acc(),
                p.data_store(PARITY + row),
            )

    for row in range(4):
        ask(row, False)

    def decide(history):
        if len(history) == 4:
            n = history.count("1")
            if n == 2:
                a.emit(p.trap())  # outside the single-error contract
            elif n in (0, 4):
                a.branch("jmp", "pack")
            else:
                a.branch("jmp", "again" + str(history.index("1" if n == 1 else "0")))
            return
        a.emit(p.data_load(PARITY + len(history)), p.skip_ne(0))
        a.branch("jmp", "even" + history)
        decide(history + "1")
        a.label("even" + history)
        decide(history + "0")

    decide("")
    for row in range(4):
        a.label("again" + str(row))
        ask(row, True)
        a.branch("jmp", "pack")

    # Transpose 4 x 8 bits without a pointer or host assistance. Move the
    # partially built table by one address instead of indexing it.
    a.label("pack")
    a.emit(p.count(8))
    a.label("column")
    a.emit(p.word_clear())
    for row in range(4):
        a.emit(
            p.data_load(RAW + row),
            p.acc_load(0),
            p.acc_xor_rx(),
            *[p.crc_msb(0)] * 7,
            *[p.crc_lsb(0)] * (7 - row),
            p.rx_from_acc(),
            p.acc_load(0),
            p.word_add(),
        )
        a.emit(
            p.data_load(RAW + row),
            p.acc_load(0),
            p.acc_xor_rx(),
            p.crc_lsb(0),
            p.rx_from_acc(),
            p.data_store(RAW + row),
        )
    for j in range(7):
        a.emit(p.data_load(SIGNATURE + j + 1), p.data_store(SIGNATURE + j))
    a.emit(p.word_read(), p.data_store(SIGNATURE + 7))
    a.branch("loop", "column")
    store(a, READY, 1)
    a.emit(p.halt())
    return a.finish().words


def worker(half):
    a = new()
    a.label("idle")
    wait_for(a, START + half, 1)
    for j in range(4 * half, 4 * half + 4):
        # Four bits from each output wire. Bit zero says whether it is
        # inverted. Remove that inversion to get the input number.
        a.emit(p.data_load(SIGNATURE + j))
        for signature in range(16):
            a.emit(p.skip_ne(signature))
            a.branch("jmp", f"bit{j}_{signature}")
        a.emit(p.trap())
        for signature in range(16):
            invert = signature & 1
            source = (signature >> 1) ^ (7 if invert else 0)
            a.label(f"bit{j}_{signature}")
            a.emit(p.data_load(INPUT + source + 8 * invert))
            a.branch("jmp", f"put{j}")
        a.label(f"put{j}")
        a.emit(p.data_store(OUTPUT + j))
    store(a, START + half, 0)
    a.branch("jmp", "idle")
    return a.finish().words


def transform(a, data, clock):
    for j in reversed(range(8)):
        a.emit(
            p.wait_pin(clock, 1),
            p.acc_load(0),
            p.rx_from_acc(),
            p.in_bit(data),
            p.data_store(INPUT + j),
            p.acc_load(1),
            p.acc_xor_rx(),
            p.rx_from_acc(),
            p.data_store(INPUT + j + 8),
            p.wait_pin(clock, 0),
        )
    for half in range(2):
        store(a, START + half, 1)
    for half in range(2):
        wait_for(a, START + half, 0)


def answer(a, data, clock, open_drain=False):
    for j in reversed(range(8)):
        a.emit(
            p.data_load(OUTPUT + j),
            p.copy_rx(),
            p.shift(data, enable=open_drain, invert=open_drain),
            p.wait_pin(clock, 1),
            p.wait_pin(clock, 0),
        )


def spi():
    a = new()
    wait_for(a, READY, 1)
    a.label("idle")
    a.emit(p.wait_pin(CS, 1), p.wait_pin(CS, 0))
    transform(a, MOSI, SCK)
    a.emit(p.direction(1 << MISO))
    answer(a, MISO, SCK)
    a.emit(p.direction(0))
    a.branch("jmp", "idle")
    return a.finish().words


def i2c():
    # A single write, STOP, then a single read from address 0x2A. No
    # stretching. TX is recomputed before the ninth clock of the write.
    a = new()
    wait_for(a, READY, 1)

    def start(address):
        a.emit(p.wait_pin(SCL, 1), p.wait_pin(SDA, 1), p.wait_pin(SDA, 0), p.wait_pin(SCL, 0))
        for _ in range(8):
            a.emit(p.wait_pin(SCL, 1), p.in_bit(SDA), p.wait_pin(SCL, 0))
        a.emit(p.skip_ne(address), p.jump(len(a.words) + 3, WIDE), p.trap())

    def ack():
        a.emit(p.direction(1 << SDA), p.wait_pin(SCL, 1), p.wait_pin(SCL, 0), p.direction(0))

    def stop():
        a.emit(p.wait_pin(SDA, 0), p.wait_pin(SCL, 1), p.wait_pin(SDA, 1))

    a.emit(p.out(0))
    a.label("idle")
    start(0x54)
    ack()
    transform(a, SDA, SCL)
    ack()
    stop()
    start(0x55)
    ack()
    answer(a, SDA, SCL, True)
    a.emit(p.direction(0), p.wait_pin(SCL, 1), p.wait_pin(SCL, 0))
    stop()
    a.branch("jmp", "idle")
    return a.finish().words


def images():
    return [learner(), spi(), worker(0), worker(1), i2c()]
