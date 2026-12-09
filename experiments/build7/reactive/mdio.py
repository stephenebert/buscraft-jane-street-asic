# SPDX-License-Identifier: Apache-2.0
"""Clause 22 PHY 1, fixed 32-bit preamble and one trailing clock."""

from tools import protocol_program as p


def assemble():
    a = p.Assembler("flex-quad-wide-v1", instruction_set=p.WORD_INSTRUCTION_SET)
    mdc, mdio = 0, 1
    rise, fall = p.wait_pin(mdc, 1), p.wait_pin(mdc, 0)

    def clocks(name, n, sample=False):
        a.emit(p.count(n))
        a.label(name)
        a.emit(rise)
        if sample:
            a.emit(p.in_bit(mdio))
        a.emit(fall)
        a.branch("loop", name)

    def match(value, target):
        a.emit(p.skip_ne(value))
        a.branch("jmp", target)

    # SRAM is cleared by reset. Each register has two successive cells,
    # high byte first. For 16 and 17 use RX, for the cached XOR use ACC.
    base = {16: 0, 17: 2, 18: 4}

    a.label("frame")
    clocks("preamble", 32)
    a.emit(rise)
    a.branch("jpin", "bad_start", mdio, 1)
    a.emit(fall)
    clocks("start_op_phy", 8, sample=True)  # ST[0], OP[1:0], PHY[4:0]
    match(0b1_01_00001, "write")
    match(0b1_10_00001, "read")
    clocks("ignore_address", 5)
    a.label("ignore")
    clocks("ignore_turnaround_and_data", 18)
    a.label("tail")
    clocks("trailing_clock", 1)
    a.branch("jmp", "frame")

    a.label("bad_start")
    a.emit(fall)
    clocks("ignore_header", 8)
    a.branch("jmp", "ignore_address")

    for op, regs in (("write", (16, 17)), ("read", (16, 17, 18))):
        a.label(op)
        a.emit(p.acc_load(0), p.rx_from_acc())
        clocks(op + "_address", 5, sample=True)
        for reg in regs:
            match(reg, op + str(reg))
        a.branch("jmp", "ignore")

    for reg in (16, 17):
        a.label("write" + str(reg))
        clocks(f"turnaround_{reg}", 2)
        for byte in (0, 1):
            # Hold the other register's byte in ACC across eight RX shifts.
            # After the XOR, ACC:RX contains (computed byte, written byte).
            a.emit(p.data_load(base[reg ^ 1] + byte), p.acc_load(0), p.acc_xor_rx())
            clocks(f"receive_{reg}_{byte}", 8, sample=True)
            a.emit(p.acc_xor_rx(), p.data_store(base[reg] + byte),
                   p.data_store(base[18] + byte))
        a.branch("jmp", "tail")

    for reg in (16, 17, 18):
        a.label("read" + str(reg))
        for byte in (0, 1):
            a.emit(p.data_load(base[reg] + byte))
            if reg == 18:
                a.emit(p.rx_from_acc())
            if byte == 0:
                a.emit(p.copy_rx(reverse=True))
        a.branch("jmp", "send")

    # TX holds the high byte in wire order, RX the unreversed low byte.
    # Stay released through Z. Drive zero after that clock's falling edge.
    a.label("send")
    a.emit(p.out(0), rise, fall, p.direction(1 << mdio))
    for byte in (0, 1):
        if byte == 1:
            a.emit(p.copy_rx(reverse=True))
        a.emit(p.count(8))
        a.label(f"send_{byte}")
        a.emit(p.edge_shift(mdc, 0, mdio))
        a.branch("loop", f"send_{byte}")
    a.emit(rise, fall, p.direction(0))
    a.branch("jmp", "tail")
    return a.finish().words
