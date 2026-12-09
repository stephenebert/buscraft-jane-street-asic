# SPDX-License-Identifier: Apache-2.0
"""Digital Manchester receiver, Buscraft Build 7, 50 MHz."""

from experiments.build7.census.interface import delay, new, op
import crc

ROUTES = (0xCBA0, 0xFED1, 0x0432, 0x9432)


def sampler():
    """Read UIO0. Output one strobe, data, and alternating byte select on UIO2..4."""
    p = new()
    p.emit(op.out(0), op.direction(14), op.wait_pin(0, 0))
    # Two paths per bit. Jump from the first half of the next bit to the
    # matching edge wait. In steady state the mid-bit wait finishes at t,
    # output rises at t+1, drops at t+2, and the branch samples at t+3.
    # At the 16-bit wrap, the fall-through path pays an extra jump.
    for bit in (1, 0):
        for i in range(16):
            p.label(f"edge_{bit}_{i}")
            level = bit << 2 | int(i < 8) << 3
            p.emit(op.wait_pin(0, bit), op.out(level | 2), op.out(level))
            p.branch("jpin", f"edge_{1 - bit}_{(i + 1) % 16}", 0, bit)
        p.branch("jmp", f"edge_{bit}_0")
    return p.finish().words


def writer(odd):
    """Take every other byte. The eight-bit gap absorbs shared-SRAM stalls."""
    p = new()
    strobe, data, turn, ready = range(4)
    if odd:
        p.emit(op.out(0), op.direction(1 << ready))
    p.label("arm")
    if odd:
        # Check all 64 synchronization bits. Keep consuming through a bad
        # header so that the next fixed-length trial can still synchronize.
        p.emit(op.acc_load(0))
        for i, expected in enumerate([0x55] * 7 + [0xD5]):
            for _ in range(8):
                p.emit(op.wait_pin(strobe, 1), op.in_bit(data, right=True))
            p.emit(op.skip_ne(expected))
            p.branch("jmp", f"header_{i}")
            p.emit(op.acc_load(1))
            p.label(f"header_{i}")
    else:
        for _ in range(4):
            p.emit(op.wait_pin(turn, 1), op.wait_pin(turn, 0))
    for i in range(int(odd), 64, 2):
        p.emit(op.wait_pin(turn, int(odd)), op.wait_pin(turn, int(not odd)))
        p.emit(op.in_bit(data, right=True), op.count(7))
        p.label(f"byte_{i}")
        p.emit(op.wait_pin(strobe, 1), op.in_bit(data, right=True))
        p.branch("loop", f"byte_{i}")
        p.emit(op.data_store(i))
    if odd:
        p.emit(op.rx_from_acc(), op.skip_ne(0))
        p.branch("jmp", "accept")
        p.branch("jmp", "arm")
        p.label("accept")
        p.emit(op.set_pin(ready, 1))
        delay(p, 40000)
        p.emit(op.set_pin(ready, 0))
    else:
        p.emit(op.wait_pin(turn, 0))
    p.branch("jmp", "arm")
    return p.finish().words


def images():
    return [sampler(), crc.build(), writer(False), writer(True)]
