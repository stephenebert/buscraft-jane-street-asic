# SPDX-License-Identifier: Apache-2.0
"""Low-speed USB reply sequencer for engine 3. Each reply is fixed at assembly.

Use logical pins D+, D-, shifter feedback and GO in that order. The control
engine writes the zero-based reply number into the low byte of shared word 0
before raising GO. Private scratch words 498..511 hold the rest of that reply.
"""

from ..census.interface import delay, new, op

SCRATCH = 498


def _levels(packet):
    """Return D+ levels after SYNC, including a final stuff bit if necessary."""
    # SYNC ends with KK, i.e. one consecutive logical one.
    value, ones = 1, 1
    levels = []
    for byte in packet:
        for i in range(8):
            if byte & (1 << i):
                ones += 1
            else:
                value ^= 1
                ones = 0
            levels.append(value)
            if ones == 6:
                value ^= 1
                levels.append(value)
                ones = 0
    return levels


def _pack(levels):
    return [
        sum(bit << k for k, bit in enumerate(levels[i : i + 8]))
        for i in range(0, len(levels), 8)
    ]


def _start(p, index, levels):
    """Fill scratch during SYNC. Cycle zero is the granted command read."""
    p.label(f"packet{index}")
    # The two-clock load ends at cycle 2. Each mismatched SKIP_NE costs one.
    delay(p, 20 - (4 + index))
    p.emit(op.direction(7))  # K at cycle 20, coincident with our next SRAM slot
    packed = _pack(levels)
    now = 1
    for i, byte in enumerate(packed[1:], 1):
        if i == 8:
            delay(p, 33 - now)
            p.emit(op.out(2))  # J
            now = 34
        # The low byte is the next block number. Store grants recur every
        # four clocks. All addresses are literal in the instruction stream.
        p.emit(op.acc_load(i + 1), op.rx_from_acc(), op.acc_load(byte), op.data_store(SCRATCH + i - 1))
        now = ((now + 6) // 4) * 4 + 1
    if len(packed) <= 8:
        delay(p, 33 - now)
        p.emit(op.out(2))
        now = 34
    p.emit(op.load(packed[0]), op.count(len(levels)))
    delay(p, 67 - now - 3)
    p.branch("jmp", "sync2")


def build(packets):
    """Assemble fixed replies, each supplied as PID and any payload and CRC."""
    if not 1 <= len(packets) <= 16 or any(not 1 <= len(b) <= 11 for b in packets):
        raise ValueError("expected 1..16 nonempty USB replies up to 11 bytes each")
    encoded = [_levels(data) for data in packets]
    p = new()
    p.label("idle")
    p.emit(op.out(1), op.wait_pin(3, 0), op.wait_pin(3, 1), op.data_load(0))
    for index in range(len(packets)):
        p.emit(op.skip_ne(index))
        p.branch("jmp", f"packet{index}")
    p.emit(op.trap())
    for index, levels in enumerate(encoded):
        _start(p, index, levels)

    # Finish KJKJKJKK. RX holds the next block number throughout each octet.
    p.label("sync2")
    p.emit(op.out(1), op.acc_load(1), op.rx_from_acc())
    delay(p, 30)
    for level, clocks in ((2, 33), (1, 34), (2, 33), (1, 67 - 4)):
        p.emit(op.out(level))
        delay(p, clocks - 1)

    # Write a two-pin symbol four cycles after exposing the next packed bit.
    # Both branches take the same time. LOOP counts actual bits, never padding.
    for i, duration in enumerate((33, 33, 34, 33, 33, 34, 33, 33)):
        p.label(f"shift{i}")
        p.emit(op.shift(2), op.wait(1))
        p.branch("jpin", f"k{i}", 2, 1)
        p.emit(op.out(2))
        p.branch("jmp", f"sent{i}")
        p.label(f"k{i}")
        p.emit(op.out(1), op.wait(0))
        p.label(f"sent{i}")
        p.branch("loop", f"more{i}")
        p.branch("jmp", f"end{duration}")
        p.label(f"more{i}")
        if i < 7:
            delay(p, duration - 7)

    # No indexed load instruction. Select a literal address and account for its
    # slot. Each group of 24 symbols takes 800 clocks, including the two jumps.
    blocks = max(len(_pack(bits)) for bits in encoded)
    for i in range(1, blocks):
        p.emit(op.skip_ne(i))
        p.branch("jmp", f"read{i}")
    p.emit(op.trap())
    for i in range(1, blocks):
        p.label(f"read{i}")
        p.emit(op.data_load(SCRATCH + i - 1), op.tx_from_acc())
        start = round((8 * i) * 100 / 3)
        read = start + 233 + 3 + i + 1
        granted = ((read + 3) // 4) * 4
        next_start = round((8 * (i + 1)) * 100 / 3)
        delay(p, next_start - 4 - (granted + 4))
        p.branch("jmp", "shift0")

    # Two SE0 cells, one J cell, then release the pair and feedback.
    p.label("end34")
    p.emit(op.wait(0))
    p.label("end33")
    delay(p, 29)
    p.emit(op.out(0), op.wait(65), op.out(2), op.wait(31), op.direction(0))
    p.branch("jmp", "idle")
    return p.finish().words
