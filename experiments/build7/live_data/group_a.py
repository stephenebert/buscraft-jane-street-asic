# SPDX-License-Identifier: Apache-2.0
"""Live transmitters for the first ten census tasks. RX holds the input at entry."""
from ..census import ac97, spdif
from ..census.interface import delay, op, pulse

# The entry guard consumes about 1.9 us after bus release.
END_NS = {"pwm": 15_000}


def _parity(p):
    # ACC starts at zero. Each reflected step folds bit 0 into the next bit.
    p.emit(op.acc_xor_rx(), *([op.crc_lsb(1)] * 7))


def _avr_pdi(p):
    p.emit(op.out(3), op.direction(3))
    _parity(p)
    for name, load, parity in (
        ("stcs", op.load(0xC2), op.load(1)),
        ("value", op.copy_rx(), op.tx_from_acc()),
    ):
        pulse(p, 0, 10)
        pulse(p, 1, 8)
        p.emit(load, op.count(8))
        p.label(name)
        p.emit(op.set_pin(0, 0), op.shift(1), op.wait(7), op.set_pin(0, 1), op.wait(7))
        p.branch("loop", name)
        p.emit(op.set_pin(0, 0), parity, op.shift(1), op.wait(6), op.set_pin(0, 1), op.wait(8))
        for _ in range(2):
            pulse(p, 2, 10)
            pulse(p, 3, 10)
    p.emit(op.out(2))


def _dmx512(p):
    p.emit(op.out(1), op.direction(1))
    pulse(p, 0, 5000)
    pulse(p, 1, 800)
    for i, load in enumerate((op.load(0), op.copy_rx(), op.load(0x5A))):
        label = f"slot{i}"
        pulse(p, 0, 198)
        p.emit(load, op.count(8))
        p.label(label)
        p.emit(op.shift(0))
        delay(p, 198)
        p.branch("loop", label)
        pulse(p, 1, 600)


def _ac97(p):
    # Four clocks per cell. Data changes one tick after rising BIT_CLK,
    # with one tick of setup and at least two ticks of hold at its fall.
    p.emit(op.out(0), op.direction(7))
    delay(p, 16)
    ac97._bit(p, 0, 0)
    ac97._bit(p, 1, 0)
    for frame in range(2):
        for i in range(15, -1, -1):
            ac97._bit(p, int(i > 0), (0x9000 >> i) & 1, 40 if i == 0 else None)
        p.label(f"cmd{frame}")
        p.emit(op.out(2), op.copy_rx(reverse=True), op.out(0))
        p.branch("loop", f"cmd{frame}")
        for i in range(8):
            p.emit(
                op.set_pin(1, 1),
                op.shift(2),
                op.set_pin(1, 0),
                op.count(191) if i == 7 else op.wait(0),
            )
        ac97._zeros(p, f"pad{frame}")
        ac97._bit(p, int(frame == 0), 0)
    p.emit(op.out(2))


def _rc_encode(p):
    # Shift to released pad 2 and branch after synchronization.
    p.emit(op.out(1), op.direction(5))
    for name, load, count in (("trit", op.copy_rx(reverse=True), 8), ("tail", op.load(5), 4)):
        p.emit(load, op.count(count))
        p.branch("jmp", name + "first")
        p.label(name)
        delay(p, 3)
        p.label(name + "first")
        p.emit(op.shift(2), op.wait(1))
        p.branch("jpin", name + "one", 2, 1)
        for bit in range(2):
            if bit:
                p.label(name + "one")
            for pair in range(2):
                pulse(p, 0, 2250 if bit else 750)
                pulse(p, 1, (750 if bit else 2250) - (9 if pair else 0))
            p.branch("jmp", name + "next")
        p.label(name + "next")
        p.branch("loop", name)
    delay(p, 7)
    pulse(p, 0, 750)
    pulse(p, 1, 31 * 750)


def _usb_signalling(p):
    # Adapt the one-byte packet transmitter in packets/usb/firmware.py.
    emit, branch, label = p.emit, p.branch, p.label
    emit(op.out(2), op.direction(3), op.word_ones())
    emit(op.copy_rx(), op.word_crc16(), op.wait(114), op.direction(7))
    # The fixed sync and DATA0 PID end with two ones. The pin used for
    # incoming data is now driven by the shifter and sampled for branching.
    emit(op.count(4))
    level = 2
    for i in range(16):
        if not ((0xC380 >> i) & 1):
            level ^= 3
        emit(op.out(level))
        delay(p, (33, 34, 33)[i % 3] - 1 - (5 if i == 15 else 0))

    # Cells start five clocks after SHIFT. Six consecutive ones cost one
    # extra cell and rejoin the zero path without consuming another bit.
    for i in range(24):
        zero, one, to_j, toggled, end = [f"{name}_{i}" for name in ("z", "o", "j", "t", "e")]
        n = (33, 34, 33)[(i + 16) % 3] - (2 if i in (7, 15) else 0)
        emit(op.shift(2, invert=i >= 8), op.wait(1))
        branch("jpin", zero, 2, 0)
        branch("loop", one)
        delay(p, 32)
        label(zero)
        branch("jpin", to_j, 0, 1)
        emit(op.out(1))
        branch("jmp", toggled)
        label(to_j)
        emit(op.out(2), op.wait(0))
        label(toggled)
        emit(op.count(6))
        delay(p, n - 9)
        branch("jmp", end)
        label(one)
        delay(p, n - 5)
        label(end)
        if i in (7, 15):
            emit(op.word_read(), op.copy_rx() if i == 7 else op.tx_from_acc())
    delay(p, 5)
    emit(op.out(0), op.wait(65), op.out(2), op.wait(33), op.direction(3))


def _pwm(p):
    # W = RX + 195. Its high byte is the carry for subtraction of 61.
    # Repeat while nonnegative, then undo the final subtraction.
    p.emit(op.out(0), op.direction(15))
    p.label("reduce")
    p.emit(
        op.acc_load(0),
        op.word_load(),
        op.acc_load(195),
        op.rx_from_acc(),
        op.acc_load(0),
        op.word_add(),
        op.word_read(),
        op.tx_from_acc(),
        op.shift(1),
        op.wait(1),
    )
    p.branch("jpin", "reduce", 1, 1)
    p.emit(op.acc_load(61), op.acc_add_rx(), op.rx_from_acc(), op.count(5))
    p.label("period")
    for high in (1, 0):
        # Use three spare pads so the first bit has synchronized by the
        # time all three have shifted. Wait n clocks high and ~n & 63 low,
        # on top of fixed costs of 20 and 17 respectively.
        p.emit(op.set_pin(0, high), op.copy_rx())
        for base in (0, 3):
            p.emit(op.shift(1), op.shift(2), op.shift(3))
            for j in range(3):
                name = f"skip{high}_{base+j}"
                p.branch("jpin", name, 1 + j, 1 - high)
                delay(p, 1 << (base + j))
                p.label(name)
        delay(p, 6 if high else 2)
    p.branch("loop", "period")


def _am230x(p):
    p.emit(op.out(1), op.direction(5))
    pulse(p, 0, 15000)
    pulse(p, 1, 375)
    pulse(p, 0, 1000)
    # Compute the checksum once and keep it in ACC through all four fields.
    pulse(p, 1, 994)
    p.emit(op.acc_load(226), op.acc_add_rx())
    for i, value in enumerate((1, None, 0, 225, None)):
        name = f"byte{i}"
        p.emit(op.rx_from_acc() if i == 4 else op.wait(0))
        p.emit(
            op.copy_rx(reverse=True) if value is None else op.load(op.reverse_byte(value)),
            op.count(8),
        )
        p.branch("jmp", name + "first")
        p.label(name)
        delay(p, 4)
        p.label(name + "first")
        p.emit(op.out(0), op.shift(2))
        delay(p, 622)
        p.branch("jpin", name + "long", 2, 1)
        pulse(p, 1, 344)
        p.branch("jmp", name + "next")
        p.label(name + "long")
        pulse(p, 1, 870)
        p.label(name + "next")
        p.branch("loop", name)
    delay(p, 4)
    pulse(p, 0, 625)
    pulse(p, 1, 50)


def _ir_rc6(p):
    p.emit(op.out(1), op.direction(5), op.copy_rx(reverse=True), op.count(8))
    t = 1111
    pulse(p, 0, 6 * t)
    pulse(p, 1, 2 * t)
    for i in range(12, -1, -1):
        bit = (0x1012 >> i) & 1
        half = (2 if i == 8 else 1) * t
        pulse(p, 1 - bit, half)
        pulse(p, bit, half - (4 if i == 0 else 0))
    p.label("command")
    p.emit(op.shift(2), op.wait(1))
    p.branch("jpin", "one", 2, 1)
    pulse(p, 1, t)
    pulse(p, 0, t - 6)
    p.branch("jmp", "next")
    p.label("one")
    pulse(p, 0, t)
    pulse(p, 1, t - 5)
    p.label("next")
    p.branch("loop", "command")
    delay(p, 4)
    pulse(p, 1, 50)


def _toggle(p, name):
    # Equalize both paths. The edge occurs one clock into this three-clock block.
    p.branch("jpin", name + "high", 0, 1)
    p.emit(op.set_pin(0, 1))
    p.branch("jmp", name + "done")
    p.label(name + "high")
    p.emit(op.set_pin(0, 0), op.wait(0))
    p.label(name + "done")


def _biphase(p, name, load, count, half, invert=False):
    # Begin five clocks before the first bit, return five before the next.
    # Always toggle at the start of a bit. For ones toggle at its center too.
    p.emit(load, op.count(count))
    p.branch("jmp", name + "begin")
    p.label(name + "again")
    delay(p, 3)
    p.label(name + "begin")
    p.emit(op.shift(2, invert=invert))
    _toggle(p, name + "edge")
    p.branch("jpin", name + "zero", 2, 0)
    delay(p, half - 4)
    _toggle(p, name + "mid")
    p.branch("jmp", name + "end")
    p.label(name + "zero")
    delay(p, half)
    p.label(name + "end")
    delay(p, half - 9)
    p.branch("loop", name + "again")


def _spdif(p):
    p.emit(op.out(0), op.direction(5))
    delay(p, 5)
    w = (3, 2, 1, 2)
    spdif._subframe(p, w, 0)
    for level, width in zip((1, 0, 1, 0), (3, 1, 1, 3)):
        pulse(p, level, 25 * width)
    # The first 16 sample bits are zero. Compute P during the first bit.
    p.emit(op.out(1))
    _parity(p)
    p.emit(*([op.crc_msb(0)] * 3))  # LSB-first V, U, C, P
    delay(p, 38)
    for i in range(1, 16):
        pulse(p, 1 - i % 2, 45 if i == 15 else 50)
    _biphase(p, "audio", op.copy_rx(), 8, 25)
    _biphase(p, "status", op.tx_from_acc(), 4, 25)
    delay(p, 5)
    spdif._subframe(p, w, 0)
    p.emit(op.out(1))


def _qi(p):
    p.emit(op.out(1), op.direction(5))
    delay(p, 3750)
    # Twelve ones then the constant header 01, with odd parity and stop.
    level = 1
    for bit in [1] * 12 + [0, 1] + [0] * 8 + [1]:
        for change in (1, bit):
            level ^= change
            pulse(p, level, 625)
    for name, start in (("strength", 1), ("check", 0)):
        # Start bit. During the second start overwrite RX with header XOR x.
        p.emit(op.out(start))
        if name == "check":
            p.emit(op.acc_load(1), op.acc_xor_rx(), op.rx_from_acc(), op.acc_load(0))
        else:
            delay(p, 4)
        _parity(p)
        delay(p, 1250 - 1 - 4 - 8 - 5)
        _biphase(p, name, op.copy_rx(), 8, 625)
        _biphase(p, name + "odd", op.tx_from_acc(), 1, 625, invert=True)
        delay(p, 5)
        # Eight bits plus odd parity preserve the level going into stop.
        pulse(p, 1 - start, 625)
        pulse(p, start, 625)
    pulse(p, 1, 1250)


def emit(role, p):
    transmit = {
        "avr_pdi": _avr_pdi,
        "usb_signalling": _usb_signalling,
        "dmx512": _dmx512,
        "spdif": _spdif,
        "am230x": _am230x,
        "ir_rc6": _ir_rc6,
        "qi": _qi,
        "rc_encode": _rc_encode,
        "pwm": _pwm,
        "ac97": _ac97,
    }
    transmit[role](p)
