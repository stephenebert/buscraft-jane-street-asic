# SPDX-License-Identifier: Apache-2.0
"""A bounded USB endpoint zero. No loader commands are used during enumeration."""

from ..census.interface import new, op
from . import sampler, transmit
from .wire import ACK, STALL, DATA0, DATA1, SETUP, IN, OUT, data

# Lab simulation only. No VID/PID ownership or authorization for hardware.
DEVICE = bytes.fromhex("12 01 10 01 00 00 00 08 09 12 07 b7 00 01 00 00 00 01")
CONFIG = bytes.fromhex("09 02 12 00 01 01 00 80 19 09 04 00 00 00 ff 00 00 00")
REPLIES = [bytes([ACK]), bytes([STALL]), data(DATA1)]
for descriptor in (DEVICE, CONFIG):
    REPLIES.extend(
        [
            data(DATA1, descriptor[:8]),
            data(DATA0, descriptor[8:16]),
            data(DATA1, descriptor[16:]),
        ]
    )
REPLIES.append(data(DATA0, CONFIG[8:9]))

COMMAND, EVENT, ADDRESS, PID, FIRST = range(5)
REQUEST = 10
PENDING, RESPONSE, CHANGE, NEW_ADDRESS, SHORT, CONFIGURED = range(20, 26)


def give(p, address, value):
    p.emit(op.acc_load(value), op.rx_from_acc(), op.data_store(address))


def eq(p, value, target):
    p.emit(op.skip_ne(value))
    p.branch("jmp", target)


def expect(p, value, fail):
    ok = f"ok_{len(p.words)}"
    eq(p, value, ok)
    p.branch("jmp", fail)
    p.label(ok)


def checker():
    """Engine 1 validates EP0 tokens, PID, length and CRC before publication."""
    p = new()
    emit, branch, label = p.emit, p.branch, p.label

    def byte(name):
        if name == "token_tail":
            for i in range(3):
                wait = f"ep{i}"
                label(wait)
                branch("jpin", wait + "_bit", 3, 1)
                for _ in range(2):
                    for pin in (0, 1):
                        branch("jpin", wait, pin, 1)
                branch("jmp", "idle")
                label(wait + "_bit")
                branch("jpin", "discard", 2, 1)
                emit(op.in_bit(2, right=True), op.wait_pin(3, 0))
        emit(op.count(5 if name == "token_tail" else 8))
        label(name)
        branch("jpin", name + "_sample", 3, 1)
        branch("jpin", name, 0, 1)
        branch("jpin", name, 1, 1)
        # Sequential pin tests can straddle a differential transition.
        branch("jpin", name, 0, 1)
        branch("jpin", name, 1, 1)
        branch("jmp", "idle")
        label(name + "_sample")
        emit(op.in_bit(2, right=True), op.wait_pin(3, 0))
        branch("loop", name)

    label("idle")
    emit(op.wait_pin(3, 1))
    byte("pid")
    emit(op.data_store(PID))
    for pid in (IN, OUT, SETUP):
        eq(p, pid, "token")
    eq(p, ACK, "finish")
    eq(p, DATA0, "setup_data")
    eq(p, DATA1, "status_data")
    branch("jmp", "discard")

    label("token")
    emit(op.data_load(ADDRESS))
    byte("address")
    emit(op.data_store(FIRST), op.acc_xor_rx(), op.rx_from_acc())
    expect(p, 0, "discard")
    emit(op.data_load(FIRST), op.acc_load(31), op.acc_xor_rx(), *[op.crc_lsb(0x14)] * 8)
    byte("token_tail")
    emit(op.acc_xor_rx(), *[op.crc_lsb(0x14)] * 8, op.rx_from_acc())
    expect(p, 6, "discard")
    # Endpoint bits must be zero. The address comparison checks EP bit 0.
    # The three remaining bits were checked while consuming the tail.
    branch("jmp", "finish")

    label("setup_data")
    emit(op.word_ones())
    for i in range(8):
        byte(f"request{i}")
        emit(op.word_crc16(), op.data_store(REQUEST + i))
    branch("jmp", "crc")
    label("status_data")
    emit(op.word_ones())
    label("crc")
    for i in range(2):
        byte(f"crc{i}")
        emit(op.word_crc16())
    emit(op.word_read())
    expect(p, 1, "discard")
    emit(op.rx_from_acc())
    expect(p, 0xB0, "discard")

    label("finish")
    branch("jpin", "discard", 3, 1)
    for _ in range(3):
        for pin in (0, 1):
            branch("jpin", "finish", pin, 1)
    emit(op.wait_pin(1, 1), op.data_load(PID), op.data_store(EVENT))
    branch("jmp", "idle")
    label("discard")
    for _ in range(3):
        for pin in (0, 1):
            branch("jpin", "discard", pin, 1)
    emit(op.wait_pin(1, 1))
    branch("jmp", "idle")
    return p.finish().words


def control():
    """Engine 2 tracks SETUP, IN, OUT and ACK separately from packet reception."""
    p = new()
    emit, branch, label = p.emit, p.branch, p.label
    emit(op.out(0), op.direction(12))
    label("poll")
    emit(op.data_load(EVENT))
    eq(p, 0, "poll")
    emit(op.word_load())
    give(p, EVENT, 0)
    emit(op.word_read())
    for pid, dest in [
        (SETUP, "setup"),
        (DATA0, "request"),
        (IN, "in"),
        (ACK, "ack"),
        (OUT, "out"),
        (DATA1, "zlp"),
    ]:
        eq(p, pid, dest)
    branch("jmp", "poll")

    label("setup")
    give(p, PENDING, 1)
    give(p, RESPONSE, 0)
    give(p, CHANGE, 0)
    give(p, SHORT, 0)
    branch("jmp", "poll")
    label("request")
    emit(op.data_load(PENDING))
    expect(p, 1, "poll")
    give(p, PENDING, 0)
    emit(op.data_load(REQUEST))
    eq(p, 0x80, "read")
    expect(p, 0, "unsupported")
    emit(op.data_load(REQUEST + 1))
    eq(p, 5, "address")
    eq(p, 9, "configuration")
    branch("jmp", "unsupported")
    label("address")
    emit(
        op.data_load(REQUEST + 2),
        op.acc_load(0),
        op.acc_xor_rx(),
        op.data_store(NEW_ADDRESS),
    )
    give(p, CHANGE, 1)
    branch("jmp", "status")
    label("configuration")
    emit(op.data_load(REQUEST + 2))
    expect(p, 1, "unsupported")
    give(p, CHANGE, 2)
    label("status")
    give(p, RESPONSE, 2)
    branch("jmp", "send_ack")
    label("read")
    emit(op.data_load(REQUEST + 1))
    expect(p, 6, "unsupported")
    emit(op.data_load(REQUEST + 3))
    eq(p, 1, "device")
    expect(p, 2, "unsupported")
    give(p, RESPONSE, 6)
    emit(op.data_load(REQUEST + 6))
    eq(p, 9, "nine")
    branch("jmp", "send_ack")
    label("nine")
    give(p, SHORT, 1)
    branch("jmp", "send_ack")
    label("device")
    give(p, RESPONSE, 3)
    branch("jmp", "send_ack")
    label("unsupported")
    give(p, RESPONSE, 1)
    branch("jmp", "send_ack")

    label("in")
    emit(op.data_load(RESPONSE))
    eq(p, 0, "poll")
    emit(op.data_store(COMMAND))
    give(p, PENDING, 3)
    branch("jmp", "send")
    label("out")
    give(p, PENDING, 2)
    branch("jmp", "poll")
    label("zlp")
    emit(op.data_load(PENDING))
    expect(p, 2, "poll")
    give(p, PENDING, 0)
    give(p, RESPONSE, 0)
    branch("jmp", "send_ack")

    label("ack")
    emit(op.data_load(PENDING))
    expect(p, 3, "poll")
    give(p, PENDING, 0)
    emit(op.data_load(RESPONSE))
    eq(p, 2, "complete")
    for i in (3, 4, 6, 7):
        eq(p, i, f"next{i}")
    branch("jmp", "done")
    for i in (3, 4, 6, 7):
        label(f"next{i}")
        if i == 6:
            emit(op.data_load(SHORT))
            eq(p, 1, "tail")
        give(p, RESPONSE, i + 1)
        branch("jmp", "poll")
    label("tail")
    give(p, RESPONSE, 9)
    branch("jmp", "poll")
    label("complete")
    emit(op.data_load(CHANGE))
    eq(p, 1, "apply")
    eq(p, 2, "configured")
    branch("jmp", "done")
    label("apply")
    emit(op.data_load(NEW_ADDRESS), op.data_store(ADDRESS))
    branch("jmp", "done")
    label("configured")
    give(p, CONFIGURED, 1)
    emit(op.set_pin(2, 1))  # Public witness after ACK of SET_CONFIGURATION.
    label("done")
    give(p, RESPONSE, 0)
    branch("jmp", "poll")

    label("send_ack")
    give(p, COMMAND, 0)
    label("send")
    emit(op.wait(34), op.set_pin(3, 1), op.wait(24), op.set_pin(3, 0))
    branch("jmp", "poll")
    return p.finish().words


def images():
    return [sampler.build(), checker(), control(), transmit.build(REPLIES)]
