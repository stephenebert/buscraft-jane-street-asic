# SPDX-License-Identifier: Apache-2.0
"""Four 50 MHz engines on a common dominant-low Classical CAN bus."""
from examples.build7.buses.can_ack import (
    RX_ROUTE,
    CRC_ROUTE,
    PROFILE,
    BUS,
    GOOD,
    STROBE,
    BIT,
    crc_checker,
)
from tools.protocol_program import (
    WORD_INSTRUCTION_SET,
    Assembler,
    acc_load,
    acc_xor_rx,
    copy_rx,
    count,
    data_load,
    data_store,
    direction,
    in_bit,
    out,
    rx_from_acc,
    shift,
    skip_ne,
    wait,
    wait_pin,
)

TX_ROUTE = 0x076D  # drive/sense 5, read serial tail 6 and send request 7
APP_ROUTE = 0xE321  # read strobe 1, bit 2, CRC status 3 and drive serial tail 6
TX_ID = 0x555
ROLE = 256  # low byte 0 = receive, 1 = new transmission, 2 = retry
PUBLISHED, PENDING, SCRATCH = 260, 264, 268
TX_BUS, TAIL, REQUEST = 0, 1, 2
VALID, SERIAL_OUT = 2, 3


# Adapted from examples/build7/buses/can_ack.py. Inhibit ACK while transmitting.
def sampler():
    p = Assembler(PROFILE, instruction_set=WORD_INSTRUCTION_SET)
    p.emit(out(0), direction(6))
    p.label("idle")
    p.emit(wait_pin(BUS, 1), wait_pin(BUS, 0), count(19), wait(195))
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
                    p.emit(wait(397))
                    p.branch("jmp", f"{phase}_s{1-prev}_1")
                else:
                    p.branch("jpin", f"{phase}_got1_{run+1 if prev==1 else 1}", BUS, 1)
                    p.branch("jmp", f"{phase}_got0_{run+1 if prev==0 else 1}")
        for bit in (0, 1):
            for run in range(1, 6):
                name = f"{phase}_got{bit}_{run}"
                p.label(name)
                if bit:
                    p.emit(wait(0))  # Balance taken and non-taken JPIN at the sample point.
                p.emit(in_bit(BUS), out(2 | (bit << 2)), wait(119), out(bit << 2), wait(273))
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
                        p.emit(wait(397))
                    p.branch("jmp", "delimiter")
    p.label("delimiter")
    p.branch("jpin", "abort", BUS, 0)
    # Wait from mid-CRC-delimiter to just inside the ACK slot. CRC has settled.
    p.emit(data_load(ROLE), wait(203), skip_ne(0))
    p.branch("jmp", "check_crc")
    p.branch("jmp", "noack")
    p.label("check_crc")
    p.branch("jpin", "noack", GOOD, 0)
    p.emit(direction(7), wait(364), direction(6))
    p.label("noack")
    p.emit(wait(411))
    p.branch("jmp", "idle")
    # Flush partial CRC state with a long strobe, then seek a recessive interval.
    p.label("abort")
    p.emit(out(2), wait(975), out(0))
    p.label("quiet")
    p.emit(wait_pin(BUS, 1), count(10))
    p.label("quiet_bit")
    p.emit(wait(397))
    p.branch("jpin", "quiet", BUS, 0)
    p.branch("loop", "quiet_bit")
    p.branch("jmp", "idle")
    return p.finish()


def header():
    return "0" + format(TX_ID, "011b") + "0000001"


def reply(value):
    """Affine CRC map for the fixed identifier and one variable data byte."""
    value ^= 0xA5
    crc = 0
    for char in header() + format(value, "08b"):
        feedback = (crc >> 14) ^ int(char)
        crc = ((crc << 1) & 0x7FFF) ^ (0x4599 if feedback else 0)
    return value, crc >> 7, (crc << 1) & 255


def application():
    p = Assembler(PROFILE, instruction_set=WORD_INSTRUCTION_SET)

    def move(source, dest):
        for i in range(3):
            p.emit(data_load(source + i), data_store(dest + i))

    def initialize(address, value):
        for i, byte in enumerate(reply(value)):
            p.emit(acc_load(byte), rx_from_acc(), data_store(address + i))

    p.emit(out(0), direction(8))
    initialize(PUBLISHED, 0)
    p.emit(wait_pin(STROBE, 0))  # Ignore the pull-up before the sampler starts.
    p.label("sof")
    p.emit(wait_pin(STROBE, 1), data_load(ROLE), skip_ne(1))
    p.branch("jmp", "snapshot")
    p.branch("jmp", "header")
    p.label("snapshot")
    # Snapshot before the first identifier bit. A loss must not replace the
    # pending frame with the response to the winner.
    move(PUBLISHED, PENDING)
    p.label("header")
    p.emit(count(18))
    p.label("next_header")
    p.emit(wait_pin(STROBE, 0), wait_pin(STROBE, 1))
    p.branch("loop", "next_header")
    p.emit(data_load(ROLE), skip_ne(0))
    p.branch("jmp", "receive")
    # Each decoded strobe, including the last DLC bit, prepares the next
    # outbound bit. Stuff bits generate no strobe, so the line holds steady.
    for i, length in enumerate((8, 8, 7)):
        p.emit(data_load(PENDING + i), rx_from_acc(), copy_rx(reverse=True), count(length))
        p.label(f"serialize{i}")
        p.emit(shift(SERIAL_OUT), wait_pin(STROBE, 0), wait_pin(STROBE, 1))
        p.branch("loop", f"serialize{i}")
    p.emit(wait_pin(STROBE, 0))
    p.branch("jmp", "sof")

    p.label("receive")
    initialize(SCRATCH, 0)
    # Accumulate the contributions of the eight actual bits on the bus.
    # The three accumulators hold payload and 15 CRC bits in their high bytes.
    for i in range(8):
        p.emit(wait_pin(STROBE, 0), wait_pin(STROBE, 1))
        p.branch("jpin", f"done{i}", BIT, 0)
        for j, (a, b) in enumerate(zip(reply(0), reply(128 >> i))):
            p.emit(
                data_load(SCRATCH + j),
                rx_from_acc(),
                acc_load(a ^ b),
                acc_xor_rx(),
                data_store(SCRATCH + j),
            )
        p.label(f"done{i}")
    p.emit(count(15))
    p.label("crc")
    p.emit(wait_pin(STROBE, 0), wait_pin(STROBE, 1))
    p.branch("loop", "crc")
    # Wait until CRC completion. The CRC engine also uses its status
    # pin as scratch during the calculation, so do not sample that pin early.
    p.emit(wait(790))
    p.branch("jpin", "sof", VALID, 0)
    move(SCRATCH, PUBLISHED)
    p.branch("jmp", "sof")
    return p.finish()


def transmitter():
    p = Assembler(PROFILE, instruction_set=WORD_INSTRUCTION_SET)

    def role(value):
        p.emit(acc_load(value), rx_from_acc(), data_store(ROLE))

    p.emit(out(0), direction(0))
    p.label("ready")
    role(0)
    p.emit(wait_pin(REQUEST, 1), wait_pin(REQUEST, 0))
    role(1)
    p.label("send")
    prev, run = None, 0
    for i, bit in enumerate(map(int, header())):
        if run == 5:
            p.emit(direction(prev), wait(398))
            prev, run = 1 - prev, 1
        p.emit(direction(1 - bit))
        if bit and 1 <= i <= 11:
            # A dominant bus while we have released the identifier means loss.
            p.emit(wait(198))
            p.branch("jpin", "lost", TX_BUS, 0)
            p.emit(wait(198))
        else:
            p.emit(wait(394 if i == 18 else 398))
        run = run + 1 if prev == bit else 1
        prev = bit
    assert run < 5
    p.emit(count(23))
    p.branch("jmp", f"s{prev}_{run}")

    # 400 clocks per wire bit. The LOOP count excludes the inserted bits.
    for prev in (0, 1):
        for run in range(1, 6):
            p.label(f"s{prev}_{run}")
            if run == 5:
                p.emit(wait(1), direction(prev), wait(395))
                p.branch("jmp", f"s{1-prev}_1")
            else:
                p.branch("jpin", f"got1_{run+1 if prev else 1}", TAIL, 1)
                p.branch("jmp", f"got0_{1 if prev else run+1}")
    for bit in (0, 1):
        for run in range(1, 6):
            p.label(f"got{bit}_{run}")
            if bit:
                p.emit(wait(0))
            p.emit(direction(1 - bit), wait(395))
            p.branch("loop", f"s{bit}_{run}")
            p.branch("jmp", f"last{bit}" if run == 5 else "delimiter")
    for bit in (0, 1):
        p.label(f"last{bit}")
        p.emit(wait(0), direction(bit), wait(396))
        p.branch("jmp", "delimiter")
    p.label("delimiter")
    p.emit(wait(0), direction(0), wait(598))
    p.branch("jpin", "ready", TX_BUS, 0)
    # No ACK. Reissue the unchanged snapshot after a recessive guard interval.
    p.branch("jmp", "quiet")
    p.label("lost")
    p.emit(direction(0))
    role(0)
    p.label("quiet")
    p.emit(wait_pin(TX_BUS, 1), count(22))
    p.label("guard")
    p.emit(wait(397))
    p.branch("jpin", "quiet", TX_BUS, 0)
    p.branch("loop", "guard")
    role(2)
    p.branch("jmp", "send")
    return p.finish()


def images():
    return [
        (RX_ROUTE, sampler()),
        (CRC_ROUTE, crc_checker()),
        (TX_ROUTE, transmitter()),
        (APP_ROUTE, application()),
    ]
