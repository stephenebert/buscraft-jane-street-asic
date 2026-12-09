# SPDX-License-Identifier: Apache-2.0
"""Single-byte responses for the last ten transmit roles in the prior draw."""

from zlib import crc32

from ..census import cec, em4100, em4305, flexray, swim, usb_power_delivery
from ..census.interface import delay, op, pulse, wave


END_NS = {"flexray": 36_000, "sdcard_sd": 155_000}


def _parity(p, width=8, skip=0):
    # Fold one more input bit into bit 7 on each polynomial-0x80 step.
    p.emit(op.acc_load(0), op.acc_xor_rx())
    p.emit(*[op.crc_msb(0)] * skip)
    p.emit(*[op.crc_msb(0x80)] * (width - 1))
    p.emit(op.tx_from_acc(), *[op.shift(2)] * 7)


def _sink_bit(p, early, late, period, tail=0):
    # Every bit starts low. A one releases the line at the first deadline.
    p.emit(op.direction(1))
    delay(p, early - 1)
    p.emit(op.shift(0, enable=True, invert=True))
    delay(p, late - early - 1)
    p.emit(op.direction(0))
    delay(p, period - late - 1 - tail)


def _swim(p):
    p.emit(op.out(0), op.direction(0), op.copy_rx(reverse=True))
    swim._low_high(p, 1600, 500)
    swim._packet(p, 2, 3)
    for value in (1, 0, 1, 0x20):
        swim._packet(p, value, 8)
    swim._low_high(p, 250, 25)
    for i in range(8):
        _sink_bit(p, 25, 250, 275, tail=17 if i == 7 else 0)
    _parity(p)
    _sink_bit(p, 25, 250, 275)
    swim._low_high(p, 25, 250)


def _cec(p):
    p.emit(op.out(0), op.direction(0), op.copy_rx(reverse=True))
    cec._interval(p, 4625, 5625)
    for value in (0x4F, 0x8A):
        for bit in flexray._bits((value << 2) | 1, 10):
            cec._interval(p, 750 if bit else 1875, 3000)
    for _ in range(8):
        _sink_bit(p, 750, 1875, 3000)
    for _ in range(2):
        cec._interval(p, 750, 3000)


def _stepper_motor(p):
    p.emit(op.out(2), op.direction(3), op.acc_xor_rx())
    p.emit(*[op.crc_msb(0)] * 5, *[op.crc_lsb(0)] * 5, op.rx_from_acc())
    for n in range(7):
        p.emit(op.skip_ne(n))
        p.branch("jmp", f"steps{n}")
    p.branch("jmp", "steps7")
    for n in reversed(range(8)):
        p.label(f"steps{n}")
        delay(p, 1250 - 16 - min(n, 6))
        p.branch("jmp", f"forward{n + 3}")
    for n in range(10, 0, -1):
        p.label(f"forward{n}")
        pulse(p, 3, 1250)
        pulse(p, 2, 1250)
    pulse(p, 0, 625)
    for _ in range(2):
        pulse(p, 1, 1250)
        pulse(p, 0, 1250)


def _tdm_audio(p):
    p.emit(op.out(2), op.direction(7), op.copy_rx(reverse=True))
    delay(p, 6)
    pulse(p, 3, 8)
    for frame in range(2):
        for i in range(8):
            p.emit(op.out(0) if i == 0 else op.set_pin(0, 0), op.shift(2))
            delay(p, 6)
            p.emit(op.set_pin(0, 1))
            delay(p, 6 if i == 7 else 7)
        p.emit(op.count(119))
        label = f"zeros{frame}"
        p.label(label)
        pulse(p, 0, 8)
        pulse(p, 1, 7)
        p.branch("loop", label)
        sync = 2 if frame == 0 else 0
        pulse(p, sync, 8)
        pulse(p, sync | 1, 7)
        p.emit(op.copy_rx(reverse=True))
    p.emit(op.out(0))


def _sdcard_sd(p):
    p.emit(op.out(3), op.direction(3))
    header = flexray._bits(0x48000001, 32)
    # CRC7 lives in ACC[7:1], with the polynomial shifted one place.
    seed = flexray._crc(header, 7, 9, 0)
    p.emit(op.acc_load(seed << 1), op.acc_xor_rx(), *[op.crc_msb(0x12)] * 8)
    p.emit(op.copy_rx(reverse=True))
    delay(p, 117)
    wave(p, ((bit | clk, 64) for bit in header for clk in (0, 2)))
    for i in range(16):
        p.emit(op.set_pin(1, 0))
        p.emit(op.set_pin(0, 1) if i == 15 else op.shift(0))
        delay(p, 62)
        p.emit(op.set_pin(1, 1))
        if i == 7:
            p.emit(op.rx_from_acc(), op.copy_rx(reverse=True))
            delay(p, 61)
        else:
            delay(p, 63)
    wave(p, ((1 | clk, 64) for _ in range(8) for clk in (0, 2)))


def _manchester(p, half, invert=False, tail=0):
    # Loop back the first half to complement it at the exact mid-bit edge.
    high = f"high{len(p.words)}"
    finish = f"finish{len(p.words)}"
    p.emit(op.shift(0, invert=invert))
    delay(p, half - 2)
    p.branch("jpin", high, 0, 0)
    p.emit(op.out(0))
    p.branch("jmp", finish)
    p.label(high)
    p.emit(op.out(1), op.wait(0))
    p.label(finish)
    delay(p, half - 2 - tail)


def _ook(p):
    p.emit(op.out(1), op.direction(1), op.copy_rx(reverse=True))
    delay(p, 3500)
    wave(p, ((v, 500) for bit in [1] * 8 + [0] for v in (1 - bit, bit)))
    for _ in range(8):
        _manchester(p, 500, invert=True)
    pulse(p, 0, 500)
    pulse(p, 1, 500)


def _em4100(p):
    p.emit(op.out(1), op.direction(1), op.word_load())
    delay(p, 1398)
    p.emit(op.count(2))
    p.label("tag")
    fixed = [1] * 9
    for nibble in [5, 10] * 4:
        fixed += em4100._nibble(nibble) + [0]
    p.emit(op.copy_rx(reverse=True))
    wave(p, ((v, 640) for bit in fixed for v in (bit, 1 - bit)))
    for skip in (0, 4):
        for i in range(4):
            _manchester(p, 640, tail=13 + skip if i == 3 else 0)
        _parity(p, width=4, skip=skip)
        if skip == 0:
            _manchester(p, 640, tail=5)
            p.emit(op.copy_rx(reverse=True), *[op.shift(2)] * 4)
        else:
            # The two nibbles' column XOR occupies the upper half of ACC.
            _manchester(p, 640, tail=9)
            p.emit(op.acc_load(0), op.acc_xor_rx(), *[op.crc_msb(0)] * 4)
            p.emit(op.acc_xor_rx(), op.rx_from_acc(), op.copy_rx(reverse=True))
    for _ in range(4):
        _manchester(p, 640)
    pulse(p, 0, 640)
    pulse(p, 1, 637)
    p.emit(op.word_read())
    p.branch("loop", "tag")
    p.emit(op.wait(0), op.out(0))  # Balance the next iteration's COPY_RX.


def _affine_bytes(p, transform, size):
    # W retains x, TX exposes one input bit at a time on spare UIO3.
    # Each output byte is an affine function of x over GF(2). Store the
    # constant plus the selected basis deltas, retaining original byte order.
    p.emit(op.word_load())
    base = transform(0)
    for index in range(size):
        p.emit(op.word_read(), op.copy_rx(), op.acc_load(base[index]), op.rx_from_acc())
        for bit in range(8):
            delta = base[index] ^ transform(1 << bit)[index]
            label = f"omit{index}_{bit}"
            p.emit(op.shift(3), op.wait(1))
            p.branch("jpin", label, 3, 0)
            p.emit(op.acc_load(delta), op.acc_xor_rx(), op.rx_from_acc())
            p.label(label)
        p.emit(op.data_store(index))


def _flexray(p):
    p.emit(op.out(1), op.direction(9))
    header = [0, 0, 1, 0, 0] + flexray._bits(1, 11) + flexray._bits(1, 7)
    header += flexray._bits(flexray._crc(header[3:], 11, 0x385, 0x01A), 11) + [0] * 6

    def check(x):
        bits = header + flexray._bits(x, 8) + [0] * 8
        return flexray._crc(bits, 24, 0x5D6DCB, 0xFEDCBA).to_bytes(3, "big")

    _affine_bytes(p, check, 3)
    # The final store fixes the SRAM slot phase. TSS begins on slot 0,
    # and each 100-clock byte retains that phase through the CRC reads.
    p.emit(op.direction(1))
    delay(p, 130)
    line = [0] * 9 + [1]
    for i in range(0, 40, 8):
        line += [1, 0] + header[i:i + 8]
    wave(p, ((v, 10) for v in line))
    for i in range(5):
        pulse(p, 1, 4)
        if i == 0:
            p.emit(op.word_read(), op.copy_rx(reverse=True))
            delay(p, 4)
        elif i == 1:
            p.emit(op.load(0))
            delay(p, 5)
        else:
            p.emit(op.data_load(i - 2), op.copy_rx(reverse=True))
            delay(p, 3)
        pulse(p, 0, 10)
        for _ in range(8):
            p.emit(op.shift(0))
            delay(p, 9)
    wave(p, [(1, 10), (0, 10), (1, 110)])


def _rf_row(p, index):
    # SRAM holds the LSB-first byte and its ninth bit (parity or stop).
    # RX counts symbols, W saves the ninth bit, COUNT times the carrier.
    prefix = f"data{index}"
    p.emit(op.data_load(index), op.word_load(), op.copy_rx())
    p.emit(op.acc_load(0), op.rx_from_acc(), op.acc_load(1))
    p.label(prefix)
    p.emit(op.set_pin(0, 1), op.shift(3), op.wait(1))
    p.branch("jpin", prefix + "one", 3, 1)
    p.emit(op.count(16))
    p.branch("jmp", prefix + "rf")
    p.label(prefix + "one")
    p.emit(op.count(30), op.wait(0))
    p.label(prefix + "rf")
    delay(p, 13)
    p.emit(op.set_pin(0, 0))
    delay(p, 19)
    p.label(prefix + "middle")
    p.emit(op.set_pin(0, 1), op.wait(18), op.set_pin(0, 0), op.wait(17))
    p.branch("loop", prefix + "middle")
    # Use the last of the 18 or 32 field periods for the next bit setup.
    p.emit(op.set_pin(0, 1), op.acc_add_rx(), op.rx_from_acc(), op.acc_load(1))
    p.emit(op.skip_ne(8))
    p.branch("jmp", prefix + "parity")
    p.emit(op.skip_ne(9))
    p.branch("jmp", prefix + "exit")
    delay(p, 13)
    p.branch("jmp", prefix + "low")
    p.label(prefix + "parity")
    p.emit(op.word_read(), op.tx_from_acc(), op.acc_load(8), op.rx_from_acc(), op.acc_load(1))
    delay(p, 8)
    p.branch("jmp", prefix + "low")
    p.label(prefix + "low")
    p.emit(op.set_pin(0, 0))
    p.branch("jpin", prefix + "continuous", 3, 1)
    delay(p, 720)
    p.label(prefix + "continuous")
    delay(p, 17)
    p.branch("jmp", prefix)
    p.label(prefix + "exit")
    delay(p, 13)
    p.emit(op.set_pin(0, 0))
    p.branch("jpin", prefix + "finish", 3, 1)
    delay(p, 720)
    p.label(prefix + "finish")
    delay(p, 17)


def _em4305(p):
    p.emit(op.out(0), op.direction(9), op.acc_xor_rx())
    p.emit(*[op.crc_msb(0x80)] * 7, *[op.crc_lsb(0)] * 7)
    p.emit(op.data_store(0), op.copy_rx())
    for _ in range(8):
        p.emit(op.shift(3), op.wait(1), op.in_bit(3))
    p.emit(op.data_store(1), op.acc_load(0), op.acc_xor_rx())
    # Reconstruct x in RX, then XOR with the mirrored byte in ACC.
    p.emit(op.copy_rx())
    for _ in range(8):
        p.emit(op.shift(3), op.wait(1), op.in_bit(3))
    p.emit(op.acc_xor_rx(), op.rx_from_acc(), op.acc_load(0), op.data_store(2))
    # The final zero of each fixed field has a 720-clock gap. Schedule
    # the next row's seven setup clocks there, beginning on SRAM slot 0.
    delay(p, 55 * 40 + 1)
    header = [0] + em4305._row(2, 3) + em4305._row(10, 6)
    spacer = em4305._row(0x7E, 8)
    for index, fixed in enumerate((header, spacer, spacer)):
        em4305._send(p, fixed[:-1])
        em4305._carrier(p, 18)
        delay(p, 713)
        _rf_row(p, index)
    p.emit(op.count(160))
    p.label("exit_carrier")
    pulse(p, 1, 20)
    pulse(p, 0, 20)
    pulse(p, 1, 20)
    pulse(p, 0, 19)
    p.branch("loop", "exit_carrier")


def _encode_nibble(p, bit=0, value=0):
    # Each path consumes four TX bits in 16 clocks, then loads one 5b code.
    if bit == 4:
        p.emit(op.load(usb_power_delivery._CODES[value]))
        p.branch("jmp", "symbol")
        return
    label = f"nibble{bit}_{value}"
    p.emit(op.shift(3), op.wait(1))
    p.branch("jpin", label, 3, 1)
    _encode_nibble(p, bit + 1, value)
    p.label(label)
    _encode_nibble(p, bit + 1, value | (1 << bit))


def _toggle(p, name):
    p.branch("jpin", name + "high", 0, 0)
    p.emit(op.set_pin(0, 0))
    p.branch("jmp", name + "done")
    p.label(name + "high")
    p.emit(op.set_pin(0, 1), op.wait(0))
    p.label(name + "done")


def _usb_power_delivery(p):
    def check(x):
        return crc32(bytes([0x6F, 0x11, x, 0, 0x34, 0x12])).to_bytes(4, "little")

    p.emit(op.out(1), op.direction(9))
    _affine_bytes(p, check, 4)
    p.emit(op.word_read(), op.word_clear(), op.data_store(4))
    # Align the first SOP edge to SRAM slot zero. Each 4-bit preamble group
    # returns CC1 high, so the 64 bits need only one counted loop.
    delay(p, 495)
    p.emit(op.load(24), op.count(16))
    p.label("preamble")
    delay(p, 2)
    wave(p, [(0, 166), (1, 83), (0, 83), (1, 166), (0, 83), (1, 80)])
    p.branch("loop", "preamble")
    p.label("symbol")
    p.emit(op.count(5))
    p.label("boundary")
    _toggle(p, "start")
    p.emit(op.shift(3))
    delay(p, 77)
    p.branch("jpin", "steady", 3, 0)
    p.emit(op.wait(0))
    _toggle(p, "mid")
    p.label("after_mid")
    p.branch("loop", "more")
    # At clock 86 of the fifth bit, advance the symbol index in W.
    p.emit(op.word_read(), op.acc_load(1), op.acc_add_rx(), op.rx_from_acc(), op.word_load())
    symbols = [24, 24, 24, 17]
    for byte in [0x6F, 0x11, None, 0, 0x34, 0x12]:
        if byte is None:
            symbols += [(4, 0), (4, 1)]
        else:
            symbols.extend(usb_power_delivery._CODES[(byte >> s) & 15] for s in (0, 4))
    symbols.extend((i, half) for i in range(4) for half in (0, 1))
    symbols.append(13)
    for index in range(1, len(symbols) + 1):
        p.emit(op.skip_ne(index))
        p.branch("jmp", f"dispatch{index}")
    p.label("steady")
    delay(p, 3)
    p.branch("jmp", "after_mid")
    p.label("more")
    delay(p, 78)
    p.branch("jmp", "boundary")
    for index, symbol in enumerate(symbols[1:], 1):
        p.label(f"dispatch{index}")
        # Every symbol reaches its COUNT at clock 164, including SRAM reads.
        if isinstance(symbol, tuple):
            address, high = symbol
            read_at = 136 + 2 * ((index - 1) % 2)
            delay(p, read_at - 92 - index)
            p.emit(op.data_load(address), op.copy_rx())
            delay(p, 142 - read_at - 4 * high)
            p.branch("jmp", "upper" if high else "encode")
        else:
            delay(p, 70 - index)
            p.emit(op.load(symbol))
            p.branch("jmp", "symbol")
    p.label("upper")
    p.emit(*[op.shift(3)] * 4)
    p.label("encode")
    _encode_nibble(p)
    p.label(f"dispatch{len(symbols)}")
    delay(p, 73 - len(symbols))
    _toggle(p, "close")
    delay(p, 164)
    p.emit(op.out(1))


def emit(role, p):
    writers = {
        "swim": _swim,
        "flexray": _flexray,
        "usb_power_delivery": _usb_power_delivery,
        "stepper_motor": _stepper_motor,
        "em4305": _em4305,
        "cec": _cec,
        "sdcard_sd": _sdcard_sd,
        "em4100": _em4100,
        "tdm_audio": _tdm_audio,
        "ook": _ook,
    }
    writers[role](p)
