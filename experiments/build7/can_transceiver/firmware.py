# SPDX-License-Identifier: Apache-2.0
"""One push-pull CAN TXD engine, one input-only RXD, shared ACK requests."""
from ..can_arbitration.firmware import (
    APP_ROUTE,
    BUS,
    CRC_ROUTE,
    GOOD,
    PROFILE,
    REQUEST,
    ROLE,
    TAIL,
    TX_ROUTE,
    application,
    crc_checker,
    header,
)
from tools.protocol_program import (
    Assembler,
    WORD_INSTRUCTION_SET,
    acc_load,
    count,
    data_load,
    data_store,
    direction,
    in_bit,
    out,
    rx_from_acc,
    skip_ne,
    wait,
    wait_pin,
)

RX_ROUTE = 0x3A90  # UIO0 is input-only. Only UIO1 and UIO2 are driven here.
RXD = 3  # Engine 2's fourth logical pin reads UIO0.
ACK = 257  # Engine 0 sets the request. Engine 2 clears it on acceptance.


# Adapted from the arbitration sampler. A valid incoming frame requests a
# dominant ACK on the very same TXD pin used for the node's own data.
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
    # Publish near the ACK boundary. The TX engine polls the request even after loss.
    p.emit(data_load(ROLE), wait(190), skip_ne(0))
    p.branch("jmp", "check_crc")
    p.branch("jmp", "noack")
    p.label("check_crc")
    p.branch("jpin", "noack", GOOD, 0)
    p.emit(acc_load(1), rx_from_acc(), data_store(ACK), wait(360))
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


def transmitter():
    p = Assembler(PROFILE, instruction_set=WORD_INSTRUCTION_SET)

    def role(value):
        p.emit(acc_load(value), rx_from_acc(), data_store(ROLE))

    def pulse_ack(resume):
        p.emit(out(0), acc_load(0), rx_from_acc(), data_store(ACK), wait(295), out(1))
        p.branch("jmp", resume)

    p.emit(out(1), direction(1))  # Preload recessive before enabling TXD.

    p.label("ready")
    role(0)
    p.emit(wait_pin(REQUEST, 1))
    p.label("idle")
    p.emit(data_load(ACK), skip_ne(0))
    p.branch("jmp", "poll")
    pulse_ack("idle")
    p.label("poll")
    p.branch("jpin", "idle", REQUEST, 1)
    role(1)
    p.label("send")
    prev, run = None, 0
    for i, bit in enumerate(map(int, header())):
        if run == 5:
            p.emit(out(1 - prev), wait(398))
            prev, run = 1 - prev, 1
        p.emit(out(bit))
        if bit and 1 <= i <= 11:
            # A dominant bus while TXD is recessive means loss.
            p.emit(wait(198))
            p.branch("jpin", "lost", RXD, 0)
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
                p.emit(wait(1), out(1 - prev), wait(395))
                p.branch("jmp", f"s{1-prev}_1")
            else:
                p.branch("jpin", f"got1_{run+1 if prev else 1}", TAIL, 1)
                p.branch("jmp", f"got0_{1 if prev else run+1}")
    for bit in (0, 1):
        for run in range(1, 6):
            p.label(f"got{bit}_{run}")
            if bit:
                p.emit(wait(0))
            p.emit(out(bit), wait(395))
            p.branch("loop", f"s{bit}_{run}")
            p.branch("jmp", f"last{bit}" if run == 5 else "delimiter")
    for bit in (0, 1):
        p.label(f"last{bit}")
        p.emit(wait(0), out(1 - bit), wait(396))
        p.branch("jmp", "delimiter")
    p.label("delimiter")
    p.emit(wait(0), out(1), wait(598))
    p.branch("jpin", "ready", RXD, 0)
    # No ACK. Reissue the unchanged snapshot after a recessive guard interval.
    p.branch("jmp", "quiet")
    p.label("lost")
    p.emit(out(1))
    role(0)
    p.label("quiet")
    p.emit(count(220))
    p.label("guard")
    # Service the winner while waiting to retry. Poll every 40–43 clocks.
    p.emit(data_load(ACK), skip_ne(0))
    p.branch("jmp", "sample")
    pulse_ack("quiet")
    p.label("sample")
    p.branch("jpin", "quiet", RXD, 0)
    p.emit(wait(33))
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
