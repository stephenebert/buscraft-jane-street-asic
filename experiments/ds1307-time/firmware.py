# SPDX-License-Identifier: Apache-2.0
"""Three separate test programs for a DS1307-style time register exercise."""
from tools import protocol_program as p


def image():
    return p.Assembler("flex-quad-wide-v1", instruction_set=p.WORD_INSTRUCTION_SET)


def target():
    """Pointer zero, 3-byte write or repeated-START 3-byte read."""
    a = image()
    sda, scl = 0, 1
    high, low = p.wait_pin(scl, 1), p.wait_pin(scl, 0)

    def receive(label, bits=8):
        a.emit(p.count(bits))
        a.label(label)
        a.emit(high, p.in_bit(sda), low)
        a.branch("loop", label)

    def ack():
        a.emit(p.direction(1), high, low, p.direction(0))

    def accept(label, value):
        receive(label)
        a.emit(p.skip_ne(value))
        a.branch("jmp", label + "_ok")
        a.branch("jmp", "idle")
        a.label(label + "_ok")
        ack()

    a.emit(p.out(0))
    a.label("idle")
    a.emit(high, p.wait_pin(sda, 1), p.wait_pin(sda, 0), low)
    accept("addr", 0xD0)
    accept("ptr", 0)

    # A high first bit can be CH=1 or the setup for a repeated START.
    a.emit(high, p.in_bit(sda))
    a.branch("jpin", "write", sda, 0)
    a.label("which")
    a.branch("jpin", "write", scl, 0)
    a.branch("jpin", "restart", sda, 0)
    a.branch("jmp", "which")

    a.label("write")
    a.emit(low)
    for n in range(3):
        receive(f"rx{n}", 7 if n == 0 else 8)
        a.emit(p.data_store(n))
        ack()
    a.branch("jmp", "idle")

    a.label("restart")
    a.emit(low)
    accept("read", 0xD1)
    for n in range(3):
        a.emit(p.data_load(n), p.copy_rx(reverse=True), p.count(8))
        a.label(f"tx{n}")
        a.emit(p.shift(sda, enable=True, invert=True), high, low)
        a.branch("loop", f"tx{n}")
        a.emit(p.direction(0), high, low)
    a.branch("jmp", "idle")
    return a.finish().words


def divider(quick):
    """250 passes plus 250 overhead clocks between consecutive UIO4 rises."""
    a = image()
    a.emit(p.out(0), p.direction(1))
    a.label("period")
    a.emit(p.count(250))
    a.label("pass")
    if quick:
        a.emit(p.wait(997))  # 998 + LOOP = 999
    else:
        a.emit(*[p.wait(4095)] * 48, p.wait(3389))  # 196608 + 3390 + LOOP
    a.branch("loop", "pass")
    a.emit(p.out(1), p.wait(245), p.out(0))
    a.branch("jmp", "period")
    return a.finish().words


def increment():
    """Update BCD seconds, minutes and hours in SRAM words 0..2."""
    a = image()
    a.label("tick")
    a.emit(p.wait_pin(0, 0), p.wait_pin(0, 1))
    # Shift seconds right seven places to isolate clock halt (CH).
    a.emit(p.data_load(0), p.acc_load(0), p.acc_add_rx(),
           *[p.crc_lsb(0)] * 7, p.rx_from_acc(), p.skip_ne(1))
    a.branch("jmp", "tick")
    for n, last in enumerate((0x59, 0x59, 0x23)):
        a.emit(p.data_load(n), p.skip_ne(last))
        a.branch("jmp", f"carry{n}")
        for end in range(9, last, 16):
            a.emit(p.skip_ne(end))
            a.branch("jmp", f"decade{n}")
        a.emit(p.acc_load(1))
        a.branch("jmp", f"add{n}")
        a.label(f"decade{n}")
        a.emit(p.acc_load(7))  # 09 + 07 = 10 hex
        a.label(f"add{n}")
        a.emit(p.acc_add_rx(), p.rx_from_acc(), p.data_store(n))
        a.branch("jmp", "tick")
        a.label(f"carry{n}")
        a.emit(p.acc_load(0), p.rx_from_acc(), p.data_store(n))
    a.branch("jmp", "tick")
    return a.finish().words
