# SPDX-License-Identifier: Apache-2.0
"""Build 7 execution model. All inputs are program words, pins and a clock."""

from dataclasses import dataclass
from collections import Counter


def reverse(value, width):
    return int(f"{value:0{width}b}"[::-1], 2)


def modbus_crc(crc, byte):
    # Polynomial division in normal bit order, with reflection at the boundaries.
    dividend = (reverse(crc, 16) ^ (reverse(byte, 8) << 8)) << 8
    while dividend.bit_length() > 16:
        dividend ^= 0x18005 << (dividend.bit_length() - 17)
    return reverse(dividend, 16)


def replace_bit(value, index, bit):
    return (value & ~(1 << index)) | (bit << index)


@dataclass
class Engine:
    image: dict
    pc: int = 0
    pins: int = 1
    oe: int = 0
    tx: int = 0
    rx: int = 0
    acc: int = 0
    word: int = 0
    count: int = 0
    delay: int = 0
    watchdog: int = 0
    running: bool = True
    paused: bool = False
    done: bool = False
    fault: bool = False
    armed: bool = False
    pending: int = None

    def stop(self, reason, counts):
        counts[reason] += 1
        self.done = reason == "halt"
        self.fault = not self.done
        self.running = self.paused = self.armed = False
        self.oe = self.delay = self.watchdog = 0
        self.pending = None

    def step(self, inputs, owns_slot, memory, counts: Counter):
        """Apply one rising edge. Only the owner may modify or sample memory."""
        if not self.running:
            return
        if self.watchdog:
            self.watchdog -= 1
            if not self.watchdog:
                self.stop("timeout", counts)
                return
        if self.paused:
            return
        if self.pending is not None:
            self.acc, self.rx = divmod(self.pending, 256)
            self.pending = None
            self.pc += 1
            return
        if self.delay:
            self.delay -= 1
            return
        if self.pc not in self.image:
            self.stop("overflow" if self.pc >= 512 else "hole", counts)
            return

        ins = self.image[self.pc]
        op, arg = divmod(ins, 4096)
        byte = ins & 255
        pin = ins & 3
        level = (inputs >> pin) & 1
        target = (ins >> 2) & 1
        pair = self.acc * 256 + self.rx
        self.pc += 1
        if ins == 0:
            self.stop("halt", counts)
        elif op == 1 and arg < 16:
            self.pins = arg
        elif op == 2:
            self.delay = arg
        elif op == 3 and arg < 512:
            self.pc = arg
        elif 0x4000 <= ins <= 0x40FF:
            self.tx = byte
        elif ins == 0x4100:
            self.tx = self.rx
        elif ins == 0x4300:
            self.tx = reverse(self.rx, 8)
        elif 0x4400 <= ins <= 0x44FF:
            self.acc = byte
        elif ins == 0x4500:
            self.acc ^= self.rx
        elif ins == 0x4600:
            self.acc = (self.acc + self.rx) % 256
        elif 0x4700 <= ins <= 0x47FF:
            self.acc = (self.acc * 2) % 256 ^ (byte if self.acc >= 128 else 0)
        elif 0x4800 <= ins <= 0x48FF:
            self.acc = self.acc // 2 ^ (byte if self.acc % 2 else 0)
        elif ins == 0x4900:
            self.tx = self.acc
        elif ins == 0x4A00:
            self.rx = self.acc
        elif ins == 0x4B00:
            self.word = 0
        elif ins == 0x4B01:
            self.word = 65535
        elif ins == 0x4B02:
            self.word = pair
        elif ins == 0x4B03:
            self.acc, self.rx = divmod(self.word, 256)
        elif ins == 0x4B04:
            self.word = (self.word + pair) % 65536
        elif ins == 0x4B05:
            self.word = modbus_crc(self.word, self.rx)
        elif 0x4C00 <= ins <= 0x4FFF:
            if not owns_slot:
                counts["memory_wait_edges"] += 1
                self.pc -= 1
                return
            address = ins % 512
            if ins >= 0x4E00:
                counts["stores"] += 1
                memory[address] = pair
            else:
                counts["loads"] += 1
                self.pending = memory[address]
                self.pc -= 1
        elif op == 5 and arg < 16:
            bit = (self.tx & 1) ^ (arg >> 3)
            if arg & 4:
                self.oe = replace_bit(self.oe, pin, bit)
            else:
                self.pins = replace_bit(self.pins, pin, bit)
            self.tx >>= 1
        elif op == 6 and 1 <= arg <= 255:
            self.count = arg
        elif op == 7 and arg < 512 and self.count:
            self.count -= 1
            if self.count:
                self.pc = arg
        elif 0x8000 <= ins <= 0x8007:
            if level != target:
                self.pc -= 1
                return
        elif 0x8100 <= ins <= 0x811F:
            if level != target or not self.armed:
                self.armed = level != target
                self.pc -= 1
                return
            self.armed = False
            self.pins = replace_bit(self.pins, (arg >> 3) & 3, self.tx & 1)
            self.tx >>= 1
            counts["edge_shifts"] += 1
        elif op == 9 and arg < 8:
            if arg & 4:
                self.rx = self.rx // 2 + level * 128
            else:
                self.rx = self.rx * 2 % 256 + level
        elif op == 10 and arg < 256:
            if self.rx != byte:
                self.pc += 1
        elif op == 11 and arg < 16:
            self.oe = arg
        elif op == 12:
            if (inputs >> ((arg >> 6) & 3)) & 1 == (arg >> 8) & 1:
                self.pc = (arg >> 9) * 64 + arg % 64
                counts["pin_taken"] += 1
            else:
                counts["pin_fallthrough"] += 1
        elif ins == 0xD000:
            self.paused = True
        elif op == 14:
            self.watchdog = arg * 256
        elif op == 15 and arg < 16:
            if arg & 8:
                self.oe = replace_bit(self.oe, pin, target)
            else:
                self.pins = replace_bit(self.pins, pin, target)
        else:
            self.stop("invalid", counts)
            return
        counts[f"op_{op:X}"] += 1
        if 0x4B00 <= ins <= 0x4B05:
            counts[f"word_{byte}"] += 1
