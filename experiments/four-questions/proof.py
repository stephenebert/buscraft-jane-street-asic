# SPDX-License-Identifier: Apache-2.0
"""Check the assembled learner for every equal-parity set of four true replies.

A bit is an XOR expression. Mask bit 0 is the constant 1, higher bits are
independent variables. XOR cancels equal terms exactly. We never approximate
a branch or a carry. Either we know its value, or this proof fails.

Run two paths for the common parity and 33 for the fault. In each, the
lower seven bits of each reply are free. Bit 7 makes the parity come out
right. This includes every signed permutation and many other peripherals.

This is a small instruction-level proof, with atomic SRAM accesses, no
concurrent writes to the learner's words and correctly sampled SPI bits.
It makes no clock, synchronizer or loading claims. See bench.sv for those.
"""

from functools import reduce
from operator import xor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from firmware import learner  # noqa: E402


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def const(n):
    return tuple((n >> i) & 1 for i in range(8))


ZERO = const(0)
QUESTIONS = (0x00, 0xAA, 0xCC, 0xF0)


def responses(parity):
    for row in range(4):
        bits = tuple(2 << (7 * row + j) for j in range(7))
        yield bits + (reduce(xor, bits, parity),)


def execute(rom, parity, fault):
    true = list(responses(parity))
    ram = [(ZERO, ZERO)] * 512
    pc = count = tx = 0
    edges = samples = request = 0
    rx = acc = ZERO
    wide = ZERO + ZERO
    requests = []
    selected = False
    direction = 0
    pins = 1
    for _ in range(4096):
        w = rom[pc]
        pc += 1
        lo = w & 255
        if w == 0:
            break
        if w == 0x1008:
            pins = 8
        elif w == 0xB00D:
            direction = 13
        elif w >> 12 == 2:
            continue
        elif 0x3000 <= w <= 0x31FF:
            pc = w & 511
        elif w >> 8 == 0x40:
            tx = lo
        elif w >> 8 == 0x44:
            acc = const(lo)
        elif w == 0x4500:
            acc = tuple(map(xor, acc, rx))
        elif w in (0x4700, 0x4780):
            # CRC_MSB with feedback to bit 7 or no feedback.
            acc = (0,) + acc[:6] + (acc[6] ^ (acc[7] if lo else 0),)
        elif w == 0x4800:
            acc = acc[1:] + (0,)
        elif w == 0x4A00:
            rx = acc
        elif w == 0x4B00:
            wide = ZERO + ZERO
        elif w == 0x4B03:
            acc, rx = wide[8:], wide[:8]
        elif w == 0x4B04:
            check(all(a == 0 or b == 0 for a, b in zip(wide, rx + acc)), "possible carry")
            wide = tuple(map(xor, wide, rx + acc))
        elif 0x4C00 <= w < 0x4E00:
            acc, rx = ram[w & 511]
        elif 0x4E00 <= w < 0x5000:
            address = w & 511
            check(address < 16 or address == 42, "unexpected SRAM write")
            if address == 42:
                check(rom[pc] == 0, "early ready flag")
            ram[address] = acc, rx
        elif w == 0x5000:
            pins = (pins & ~1) | (tx & 1)
            tx >>= 1
        elif 0x6001 <= w <= 0x60FF:
            count = lo
        elif 0x7000 <= w <= 0x71FF:
            check(count > 0, "empty loop counter")
            count -= 1
            if count:
                pc = w & 511
        elif w == 0x9001:
            check(
                selected and pins & 4 and 9 <= edges <= 16 and samples == edges - 9,
                "sample outside reply",
            )
            # The external device responds to the byte actually sent.
            row = QUESTIONS.index(request)
            column = 16 - edges
            bad = fault == len(requests) * 8 + column
            rx = (true[row][column] ^ bad,) + rx[:7]
            samples += 1
        elif w == 0xA000:
            check(all(x in (0, 1) for x in rx), "branch still depends on free bits")
            if rx != ZERO:
                pc += 1
        elif w == 0xF003:
            check(not selected and pins & 12 == 8 and direction == 13, "bad CS")
            selected = True
            pins &= ~8
            edges = samples = request = 0
        elif w == 0xF006:
            check(selected and not pins & 4, "bad rising edge")
            pins |= 4
            edges += 1
            if edges <= 8:
                request = 2 * request + (pins & 1)
        elif w == 0xF002:
            check(selected and pins & 4, "bad falling edge")
            pins &= ~4
        elif w == 0xF000:
            pins &= ~1
        elif w == 0xF007:
            check(selected and not pins & 4 and edges == 16 and samples == 8, "bad frame")
            pins |= 8
            selected = False
            requests.append(request)
        else:
            raise ValueError(f"unexpected word {w:04x} at {pc - 1}")
    else:
        raise ValueError("did not halt")

    expected = list(QUESTIONS)
    if fault >= 0:
        expected.append(QUESTIONS[fault // 8])
    check(requests == expected and not selected, "wrong retry")
    check(ram[42][1] == const(1), "not ready")
    for j in range(8):
        signature = tuple(r[j] for r in true) + (0,) * 4
        check(ram[8 + j] == (ZERO, signature), f"wrong column {j}")


def main():
    rom = list(learner())
    for parity in range(2):
        for bit in range(-1, 32):
            execute(rom, parity, bit)
    print(f"PASS  {len(rom)} words. Both parities × 33 faults (including clean) × 2^28 replies.")
    print("      Correct request sequence, retry, eight SRAM columns, ready and halt.")
    # Remove the first feedback tap, then bypass the first transpose addition.
    for word, replacement in [(0x4780, 0x4700), (0x4B04, 0x2001)]:
        broken = rom.copy()
        broken[broken.index(word)] = replacement
        try:
            execute(broken, 0, -1)
        except ValueError as e:
            print(f"      Rejected {word:04x} -> {replacement:04x} ({e}).")
        else:
            raise ValueError("missed changed instruction")


if __name__ == "__main__":
    main()
