# SPDX-License-Identifier: Apache-2.0
"""Send one computed USB DATA0 logic packet for each byte clocked in after START."""
from experiments.build7.census.interface import new, delay, op


def build():
    p = new()
    emit, branch, label = p.emit, p.branch, p.label
    emit(op.out(2), op.direction(3))
    label("receive")
    emit(op.count(8), op.word_ones())
    label("input")
    emit(op.wait_pin(3, 1), op.in_bit(2), op.wait_pin(3, 0))
    branch("loop", "input")
    emit(op.copy_rx(), op.word_crc16(), op.wait(12), op.direction(7))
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
    branch("jmp", "receive")
    return p.finish().words
