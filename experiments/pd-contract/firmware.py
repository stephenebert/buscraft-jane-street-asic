# SPDX-License-Identifier: Apache-2.0
"""One-shot fixed source. CC on UIO0, shift/feedback on UIO1/2, result on UIO3."""

from zlib import crc32

from experiments.build7.census.interface import delay, new, op
from experiments.build7.census.usb_power_delivery import _CODES


def frame(header, obj=None):
    """Pack SOP through CRC into LSB-first shift bytes. Handle EOP separately."""
    data = header.to_bytes(2, "little")
    if obj is not None:
        data += obj.to_bytes(4, "little")
    data += crc32(data).to_bytes(4, "little")
    codes = [24, 24, 24, 17]
    for b in data:
        codes.extend((_CODES[b & 15], _CODES[b >> 4]))
    return sum(v << (5 * i) for i, v in enumerate(codes)).to_bytes(
        len(codes) * 5 // 8, "little"
    )


# Header and object literals follow the USB PD 2.0 SOP field layout.
# Each GoodCRC echoes the message ID. Only regular messages advance it.
STEPS = [
    ("tx", frame(0x1161, 0x00019096)),  # Source_Capabilities: 5 V / 1.5 A
    ("rx", frame(0x0041)),  # GoodCRC 0
    ("rx", frame(0x1042, 0x10019064)),  # Request: PDO 1, 1 A operating / maximum
    ("tx", frame(0x0161)),  # GoodCRC 0
    ("tx", frame(0x0363)),  # Accept 1
    ("rx", frame(0x0241)),  # GoodCRC 1
    ("tx", frame(0x0566)),  # PS_RDY 2
    ("rx", frame(0x0441)),  # GoodCRC 2
]


def toggle(p, pin, tag):
    p.branch("jpin", tag + "_up", pin, 0)
    p.emit(op.set_pin(pin, 0))
    p.branch("jmp", tag + "_end")
    p.label(tag + "_up")
    p.emit(op.set_pin(pin, 1), op.wait(0))
    p.label(tag + "_end")


def compare(p, tag):
    p.emit(op.wait(0))  # Leave two sampling edges after changing the scratch pad.
    # Compare synchronized CC and the expected scratch pad in three clocks.
    p.branch("jpin", tag + "_high", 2, 1)
    p.branch("jpin", "fail", 0, 1)
    p.branch("jmp", tag + "_ok")
    p.label(tag + "_high")
    p.branch("jpin", "fail", 0, 0)
    p.emit(op.wait(0))
    p.label(tag + "_ok")


def stream(p, mode):
    """Transmit a template or match both sampled half-levels against one."""
    rx = mode == "rx"
    pin = 2 if rx else 0
    p.label(mode)
    toggle(p, pin, mode + "_edge")
    if rx:
        compare(p, "edge")
    p.emit(op.shift(1))
    delay(p, 73 if rx else 77)
    p.branch("jpin", mode + "_steady", 1, 0)
    p.emit(op.wait(0))
    toggle(p, pin, mode + "_mid")
    p.label(mode + "_after")
    if rx:
        compare(p, "mid")
    p.branch("loop", mode + "_more")
    # Counted bytes share one dispatcher. Each skipped LOAD costs one clock
    # less than a matching LOAD. The repeated AA preamble uses the default.
    # 166 clocks per bit. The second half has 75 (receive) or 79 (send)
    # spare clocks for advancing the byte cursor and dispatching. Each
    # preamble refill saves one clock. Switching to five-bit EOP adds one.
    budget = 75 if rx else 79
    p.emit(
        op.acc_load(1), op.acc_add_rx(), op.rx_from_acc(), op.count(8), op.load(0xAA)
    )
    budget -= 5
    closes = []
    for i, (direction, body) in enumerate(STEPS):
        if direction != mode:
            continue
        # RX is a byte cursor. Each message gets 32 positions, beginning
        # with eight preamble bytes, then SOP, body, CRC and finally EOP.
        end = 32 * i + 8 + len(body)
        p.emit(op.skip_ne(end + 1))
        p.branch("jmp", f"close{i}")
        budget -= 1
        closes.append((i, budget - 1))
        for offset, value in enumerate(body):
            p.emit(op.skip_ne(32 * i + 8 + offset), op.load(value))
        p.emit(op.skip_ne(end), op.load(13), op.skip_ne(end), op.count(5))
        budget -= len(body) + 2
    delay(p, budget - 2)
    p.branch("jmp", mode)
    p.label(mode + "_steady")
    delay(p, 3)
    p.branch("jmp", mode + "_after")
    p.label(mode + "_more")
    delay(p, 74 if rx else 78)
    p.branch("jmp", mode)
    for i, clocks in closes:
        p.label(f"close{i}")
        delay(p, clocks - 1)
        p.branch("jmp", f"end{i}")


def build():
    p = new()
    delay(p, 500)
    for i, (mode, _) in enumerate(STEPS):
        if i in (3, 4):
            delay(p, 2000 if i == 3 else 5000)
        if i == 6:  # Fixed 30 ms delay before PS_RDY, no voltage feedback.
            p.emit(op.count(250))
            p.label("transition")
            delay(p, 5999)
            p.branch("loop", "transition")
        p.emit(
            op.out(5),
            op.direction(6 if mode == "rx" else 7),
            op.acc_load(32 * i),
            op.rx_from_acc(),
            op.load(0xAA),
            op.count(8),
        )
        if mode == "rx":
            p.emit(op.wait_pin(0, 0))
            delay(p, 38)
        p.branch("jmp", mode)
        p.label(f"end{i}")
        toggle(p, 2 if mode == "rx" else 0, f"close_edge{i}")
        if mode == "rx":
            compare(p, f"last{i}")
            p.emit(op.wait_pin(0, 1))
        else:
            delay(p, 164)
            p.emit(op.set_pin(0, 1), op.direction(6))
    p.emit(op.out(8))
    p.branch("jmp", "result")
    p.label("fail")
    p.emit(op.out(0))
    p.label("result")
    p.emit(op.direction(8))
    p.label("park")
    p.branch("jmp", "park")
    stream(p, "tx")
    stream(p, "rx")
    return p.finish().words
