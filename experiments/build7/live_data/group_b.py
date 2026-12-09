# SPDX-License-Identifier: Apache-2.0
"""Live payloads for census roles 11–20. RX holds the received byte."""
from ..census import maple_bus
from ..census.interface import delay, op, pulse


def _st7735(p):
    p.emit(op.out(1), op.direction(15))
    delay(p, 10)
    p.emit(op.set_pin(0, 0))
    # RAMWR, RGB565 pixel x:00, delimiting NOP.
    for i, (dc, byte) in enumerate(((0, 0x2C), (1, None), (1, 0), (0, 0))):
        load = op.copy_rx(reverse=True) if byte is None else op.load(op.reverse_byte(byte))
        p.emit(op.set_pin(3, dc), load, op.count(8))
        p.label(f"byte{i}")
        p.emit(op.shift(2), op.wait(1), op.set_pin(1, 1), op.wait(3), op.set_pin(1, 0))
        p.branch("loop", f"byte{i}")
    delay(p, 5)
    p.emit(op.set_pin(0, 1))


def _sda2506(p):
    # Composite address and readback, with no electrical turnaround.
    p.emit(op.out(4), op.direction(7))
    delay(p, 250)
    for bit in range(8):
        data = ((0x12 >> bit) & 1) << 1
        pulse(p, data | 4, 250)
        pulse(p, data | 5, 250)
    pulse(p, 4, 250)
    pulse(p, 0, 249)
    p.emit(op.copy_rx(), op.out(1), op.count(8))
    p.label("read")
    p.emit(op.shift(1), op.wait(246), op.set_pin(0, 0), op.wait(248), op.set_pin(0, 1))
    p.branch("loop", "read")
    delay(p, 250)
    p.emit(op.set_pin(2, 1))


def _manchester(p, header, count, half, first, idle=0):
    # A one starts at 'first'. UIO2 feeds the TX bit back through the
    # synchronizer. Include SHIFT, WAIT, JPIN and LOOP in the second half.
    p.emit(op.out(1), op.direction(5))
    delay(p, idle)
    p.emit(op.copy_rx(reverse=True))
    for _ in range(8 - count):
        p.emit(op.shift(2))
    p.emit(op.count(count))
    for i, bit in enumerate(header):
        level = first if bit else 1 - first
        pulse(p, level, half)
        pulse(p, 1 - level, half - (4 if i == len(header) - 1 else 0))
    p.label("bit")
    p.emit(op.shift(2), op.wait(1))
    p.branch("jpin", "one", 2, 1)
    pulse(p, 1 - first, half)
    pulse(p, first, half - 6)
    p.branch("jmp", "next")
    p.label("one")
    pulse(p, first, half)
    pulse(p, 1 - first, half - 5)
    p.label("next")
    p.branch("loop", "bit")
    delay(p, 4)
    p.emit(op.out(1))


def _dali(p):
    # Start and 0xFE, then broadcast direct arc power. Park high for stop.
    _manchester(p, [1] * 8 + [0], 8, 2083, 0, 3000)


def _ir_rc5(p):
    # Two starts, toggle 0, address 0. Discard the two high command bits.
    _manchester(p, [1, 1] + [0] * 6, 6, 1778, 1)


def _ir_nec(p):
    p.emit(op.out(1), op.direction(5))
    pulse(p, 0, 11250)
    pulse(p, 1, 5625 - 3)
    # Reload TX at each byte boundary. Complement the address and command
    # on the second pass. Three clocks before each mark cover the reload
    # or an equal-length delay in the inner loop.
    for i, load in enumerate((op.load(0x12), op.load(0x12), op.copy_rx(), op.copy_rx())):
        name = f"byte{i}"
        p.emit(load, op.count(8))
        p.branch("jmp", name + "mark")
        p.label(name)
        delay(p, 3)
        p.label(name + "mark")
        p.emit(op.out(0), op.shift(2, invert=bool(i % 2)))
        delay(p, 700)
        p.branch("jpin", name + "long", 2, 1)
        pulse(p, 1, 703 - 5)
        p.branch("jmp", name + "end")
        p.label(name + "long")
        pulse(p, 1, 2110 - 4)
        p.label(name + "end")
        p.branch("loop", name)
    delay(p, 3)
    pulse(p, 0, 703)
    # Sixteen long and sixteen short cells. Repeat at 108 ms (scaled).
    pulse(p, 1, 135000 - 16875 - 16 * (1406 + 2813) - 703)
    pulse(p, 0, 11250)
    pulse(p, 1, 2813)
    pulse(p, 0, 703)
    p.emit(op.out(1))


def _microwire(p):
    p.emit(op.out(8), op.direction(15))
    delay(p, 50)
    p.emit(op.set_pin(0, 1))
    header = (0b101 << 7) | 0x12
    for i in range(9, -1, -1):
        bit = (header >> i) & 1
        pulse(p, 9 | (bit << 2), 25)
        pulse(p, 11 | (bit << 2), 25 if i else 24)
    p.emit(op.copy_rx(reverse=True), op.set_pin(1, 0), op.count(8))
    p.label("write")
    p.emit(op.shift(2), op.wait(21), op.set_pin(1, 1), op.wait(23), op.set_pin(1, 0))
    p.branch("loop", "write")
    delay(p, 25)
    p.emit(op.out(8))


def _maple_byte(p, name, tail_cost=0):
    # Select both line levels at once to avoid a spurious falling edge.
    # Each bit has 12 clocks of setup, then 13 clocks after the strobe.
    for i in range(8):
        strobe = i % 2
        bit = f"{name}{i}"
        p.emit(op.shift(2), op.wait(1))
        p.branch("jpin", bit + "one", 2, 1)
        p.emit(op.out(1 << strobe))
        p.branch("jmp", bit + "hold")
        p.label(bit + "one")
        p.emit(op.out(3), op.wait(0))
        p.label(bit + "hold")
        delay(p, 10)
        p.emit(op.set_pin(strobe, 0))
        delay(p, 8 if i < 7 else 12 - tail_cost)


def _maple_bus(p):
    p.emit(op.out(3), op.direction(7))
    # Size ^ source ^ destination ^ command = 0x28. Keep x in TX and
    # the checksum in RX until after the three zero data bytes.
    p.emit(op.copy_rx(reverse=True), op.acc_load(0x28), op.acc_xor_rx(), op.rx_from_acc())
    delay(p, 96)
    pulse(p, 2, 13)
    for _ in range(4):
        pulse(p, 0, 12)
        pulse(p, 2, 13)
    pulse(p, 3, 12)
    p.emit(op.count(11))
    for byte in (1, 0, 0x20):
        maple_bus._byte(p, byte)
    for shift in (6, 4, 2, 0):
        maple_bus._pair(p, (9 >> (shift + 1)) & 1, (9 >> shift) & 1, 4 if shift == 0 else 0)
    _maple_byte(p, "data", 1)
    p.emit(op.copy_rx(reverse=True))
    p.label("zeros")
    maple_bus._pair(p, 0, 0, 1)
    p.branch("loop", "zeros")
    maple_bus._pair(p, 0, 0, 4)
    _maple_byte(p, "checksum")
    for v in (1, 0, 1, 0, 1, 3):
        pulse(p, v, 13)


def _tlc5620(p):
    p.emit(op.out(5), op.direction(15))
    delay(p, 25)
    for i, bit in enumerate((0, 1, 0)):
        pulse(p, 5 | (bit << 1), 25)
        pulse(p, 4 | (bit << 1), 23 if i == 2 else 25)
    p.emit(op.copy_rx(reverse=True), op.count(8))
    p.label("code")
    p.emit(op.set_pin(0, 1), op.shift(1), op.wait(22), op.set_pin(0, 0), op.wait(22))
    p.branch("loop", "code")
    pulse(p, 5, 25)
    pulse(p, 1, 25)
    p.emit(op.out(5))


def _rgb_led_ws281x(p):
    p.emit(op.out(0), op.direction(5), op.copy_rx(reverse=True))
    delay(p, 149)
    for i in range(8):
        clocks = 63 - i % 2
        p.emit(op.out(1), op.shift(2), op.wait(16))
        p.branch("jpin", f"long{i}", 2, 1)
        pulse(p, 0, clocks - 21)
        p.branch("jmp", f"end{i}")
        p.label(f"long{i}")
        delay(p, 20)
        pulse(p, 0, clocks - 40)
        p.label(f"end{i}")
    for value in (0x12, 0x34):
        for bit in range(7, -1, -1):
            high = 40 if value & (1 << bit) else 20
            pulse(p, 1, high)
            pulse(p, 0, 62 + (bit & 1) - high)


def _i2s(p):
    p.emit(op.out(0), op.direction(7))
    pulse(p, 0, 16)
    pulse(p, 1, 15)
    p.emit(op.count(2))
    p.label("frame")
    # Reload TX at the start of each left slot. WS changes one bit early.
    for i in range(8):
        p.emit(op.set_pin(0, 0), op.copy_rx(reverse=True) if i == 0 else op.wait(0))
        p.emit(op.shift(2), op.wait(12), op.set_pin(0, 1), op.wait(14))
    for i in range(8, 32):
        ws = int(15 <= i < 31)
        pulse(p, ws << 1, 16)
        pulse(p, (ws << 1) | 1, 15 if i == 31 else 16)
    p.branch("loop", "frame")
    p.emit(op.out(0))


def emit(role, p):
    transmit = {
        "st7735": _st7735,
        "sda2506": _sda2506,
        "dali": _dali,
        "ir_nec": _ir_nec,
        "microwire": _microwire,
        "ir_rc5": _ir_rc5,
        "maple_bus": _maple_bus,
        "tlc5620": _tlc5620,
        "rgb_led_ws281x": _rgb_led_ws281x,
        "i2s": _i2s,
    }
    transmit[role](p)
