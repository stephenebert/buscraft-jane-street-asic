# SPDX-License-Identifier: Apache-2.0
"""125 kbit/s one-byte Classical CAN receiver using only the candidate production ISA."""
from tools.protocol_program import (
    BYTE_INSTRUCTION_SET,
    Assembler,
    acc_load,
    acc_xor_rx,
    copy_rx,
    count,
    crc_lsb,
    direction,
    in_bit,
    out,
    rx_from_acc,
    set_pin,
    shift,
    skip_ne,
    tx_from_acc,
    wait,
    wait_pin,
)

PROFILE = "flex-sram-512"
# Bus UIO0 is wired-dominant; CLK and BIT are public pin loopbacks to engine 1.
BUS, CLK, DATA, GOOD = range(4)
# Engine 1 GPIO aliases: UIO1,UIO2,UIO4,UIO3.
STROBE, BIT, FB, SERIAL = range(4)
RX_ROUTE = 0x3A98  # owns bus0, strobe1, data2; reads GOOD3
CRC_ROUTE = 0xBC21  # reads strobe1,data2; owns feedback4 and serial3


def sampler():
    p = Assembler(PROFILE, instruction_set=BYTE_INSTRUCTION_SET)
    p.emit(out(0), direction(6))
    p.label("idle")
    p.emit(wait_pin(BUS, 1), wait_pin(BUS, 0), count(19), wait(155))
    p.branch("jmp", "h_initial")
    p.label("h_initial")
    p.branch("jpin", "h_got1_1", BUS, 1)
    p.branch("jmp", "h_got0_1")
    # The header has 19 unstuffed bits through DLC. The tail has eight data bits and 15 CRC bits.
    for phase in ("h", "t"):
        for prev in (0, 1):
            for run in range(1, 6):
                p.label(f"{phase}_s{prev}_{run}")
                if run == 5:
                    p.branch("jpin", "abort", BUS, prev)
                    p.emit(wait(317))
                    p.branch("jmp", f"{phase}_s{1-prev}_1")
                else:
                    p.branch("jpin", f"{phase}_got1_{run+1 if prev==1 else 1}", BUS, 1)
                    p.branch("jmp", f"{phase}_got0_{run+1 if prev==0 else 1}")
        for bit in (0, 1):
            for run in range(1, 6):
                name = f"{phase}_got{bit}_{run}"
                p.label(name)
                if bit:
                    p.emit(
                        wait(0)
                    )  # Balance taken and non-taken JPIN at the sample point.
                p.emit(
                    in_bit(BUS), out(2 | (bit << 2)), wait(95), out(bit << 2), wait(217)
                )
                p.branch("loop", f"{phase}_s{bit}_{run}")
                # At the next sample point the current field is complete.
                if phase == "h":
                    # The 19th unstuffed bit ends DLC. Last ID bit may be 0 or 1.
                    p.emit(skip_ne(1))
                    p.branch("jmp", name + "_ok")
                    p.emit(skip_ne(129))
                    p.branch("jmp", name + "_ok")
                    p.branch("jmp", "abort")
                    p.label(name + "_ok")
                    p.emit(count(23))
                    p.branch("jmp", f"t_s{bit}_{run}")
                else:
                    if run == 5:
                        p.branch("jpin", "abort", BUS, bit)
                        p.emit(wait(317))
                    p.branch("jmp", "delimiter")
    p.label("delimiter")
    p.branch("jpin", "abort", BUS, 0)
    # Wait from mid-CRC-delimiter to just inside the ACK slot. CRC has settled.
    p.emit(wait(165))
    p.branch("jpin", "noack", GOOD, 0)
    p.emit(direction(7), wait(291), direction(6))
    p.label("noack")
    p.emit(wait(329))
    p.branch("jmp", "idle")
    # Flush partial CRC state with a long strobe, then seek a recessive interval.
    p.label("abort")
    p.emit(out(2), wait(780), out(0))
    p.label("quiet")
    p.emit(wait_pin(BUS, 1), count(10))
    p.label("quiet_bit")
    p.emit(wait(317))
    p.branch("jpin", "quiet", BUS, 0)
    p.branch("loop", "quiet_bit")
    p.branch("jmp", "idle")
    return p.finish()


def constant_into_rx(p, value):
    last = None
    for i in range(7, -1, -1):
        bit = (value >> i) & 1
        if bit != last:
            p.emit(set_pin(SERIAL, bit), wait(1))
            last = bit
        p.emit(in_bit(SERIAL))


def crc_checker():
    p = Assembler(PROFILE, instruction_set=BYTE_INSTRUCTION_SET)
    p.emit(out(0), direction(12))
    p.label("reset_crc")
    p.emit(wait_pin(STROBE, 0), acc_load(0), rx_from_acc(), count(42))
    p.label("bit")
    p.emit(wait_pin(STROBE, 1), tx_from_acc())
    # Reflect the 15-bit polynomial 0x4599: low=0xd1, high=0x4c.
    p.branch("jpin", "input_one", BIT, 1)
    p.emit(shift(FB))
    p.branch("jmp", "have_feedback")
    p.label("input_one")
    p.emit(shift(FB, invert=True))
    p.label("have_feedback")
    # ACC=low, RX=high. Preserve high[7:1] in TX, high[0] on SERIAL.
    p.emit(copy_rx(), shift(SERIAL), crc_lsb(0), wait(0))
    p.branch("jpin", "feedback1", FB, 1)
    p.branch("jpin", "add80", SERIAL, 1)
    p.branch("jmp", "restore_plain")
    p.label("feedback1")
    p.branch("jpin", "add51", SERIAL, 1)
    p.branch("jmp", "addd1")
    for name, mask, suffix in [
        ("add80", 0x80, "plain"),
        ("addd1", 0xD1, "tapped"),
        ("add51", 0x51, "tapped"),
    ]:
        p.label(name)
        constant_into_rx(p, mask)
        p.emit(acc_xor_rx())
        p.branch("jmp", "restore_" + suffix)
    for suffix, mask in [("plain", 0), ("tapped", 0x4C)]:
        p.label("restore_" + suffix)
        for i in range(8):
            p.emit(
                shift(SERIAL, invert=bool((mask >> i) & 1)),
                wait(1),
                in_bit(SERIAL, right=True),
            )
        p.branch("jmp", "updated")
    p.label("updated")
    # A normal strobe is 96 clocks high. Long strobe resets an incomplete frame.
    p.emit(wait(115))
    p.branch("jpin", "reset_crc", STROBE, 1)
    p.branch("loop", "bit")
    p.emit(skip_ne(0))
    p.branch("jmp", "check_low")
    p.branch("jmp", "bad")
    p.label("check_low")
    p.emit(rx_from_acc(), skip_ne(0))
    p.branch("jmp", "good")
    p.label("bad")
    p.emit(set_pin(SERIAL, 0))
    p.branch("jmp", "reset_crc")
    p.label("good")
    p.emit(set_pin(SERIAL, 1))
    p.branch("jmp", "reset_crc")
    return p.finish()
