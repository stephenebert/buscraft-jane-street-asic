# SPDX-License-Identifier: Apache-2.0
"""Generate three independent host waveforms and combine them on public pins."""
from itertools import groupby


def can_bits(identifier, value, bad_crc):
    raw = f"0{identifier:011b}0000001{value:08b}"
    dividend = int(raw, 2) << 15
    while dividend.bit_length() > 15:
        dividend ^= 0xC599 << (dividend.bit_length() - 16)
    result = ""
    for bit in raw + f"{dividend ^ int(bad_crc):015b}":
        result += bit
        if result.endswith(bit * 5):
            result += "0" if bit == "1" else "1"
    # CRC delimiter, ACK slot, ACK delimiter, EOF and intermission.
    return result + "1" * 13


def lin_bits(pid):
    def byte(value):
        return "0" + f"{value:08b}"[::-1] + "1"
    return "0" * 13 + "1" + byte(0x55) + byte(pid)


def smbus_call(low, start, command, lo, hi, reject):
    # Each SCL low and high phase lasts 200 clocks. Adjust data after SCL falls.
    def byte(t, value, ack=False):
        for bit in f"{value:08b}" + ("0" if ack else "1"):
            low(6, t, t + 200)
            if bit == "0":
                low(7, t + 20, t + 420)
            t += 400
        return t

    low(7, start, start + 220)
    t = byte(start + 200, 0x54)
    t = byte(t, command)
    if not reject:
        t = byte(byte(t, lo), hi)
        low(6, t, t + 200)
        low(7, t + 400, t + 620)  # repeated START
        t = byte(t + 600, 0x55)
        t = byte(t, 0xFF, ack=True)
        t = byte(t, 0xFF)
    low(6, t, t + 200)
    low(7, t + 20, t + 400)  # STOP


def write(path):
    host = bytearray([255]) * 452_000

    def low(pin, start, end):
        for i in range(start, end):
            host[i] &= ~(1 << pin)

    # Center CAN ACK on the first LIN reply data bit and the first SMBus read bit.
    cases = [(0x123, 0xAD, 0x92, 0x90, 0xAE, 0x3F),
             (0x123, 0xAD, 0xD2, 0x91, 0, 0),
             (0x73F, 0xFF, 0x61, 0x7E, 0x16, 0x4D)]
    for i, (ident, data, pid, cmd, lo, hi) in enumerate(cases):
        start = 2000 + i * 150_000
        bad = i == 1
        bits = can_bits(ident, data, bad)
        first = start + 74_000 - (len(bits) - 12) * 320 - 160
        for j, bit in enumerate(bits):
            if bit == "0":
                low(0, first + 320*j, first + 320*(j+1))
        for j, bit in enumerate(lin_bits(pid)):
            if bit == "0":
                low(5, start + round(j*6250/3), start + round((j+1)*6250/3))
        smbus_call(low, start + 54_900, cmd, lo, hi, bad)
    with path.open("w") as f:
        for state, segment in groupby(host):
            print(len(list(segment)), f"{state:02x}", file=f)
