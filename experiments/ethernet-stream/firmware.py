# SPDX-License-Identifier: Apache-2.0
"""A fixed-length, digital Manchester CRC checker for the four-engine Buscraft."""

from experiments.build7.census.interface import new, op, delay

# Low nibble first. Every engine sees the same input on logical pin zero.
ROUTES = (0xFE10, 0x3290, 0x03A0, 0xDCB0)
FEEDBACK, HEADER, RESULT = 0, 1, 2
GOOD = (0xE3, 0x20, 0xBB, 0xDE)
TAPS = (
    (150, 151, 231, 217, 242, 215, 182, 128, 234, 243),
    (41, 24, 216, 184, 128, 128, 130, 131),
    (237, 173, 141, 141, 124, 43, 201, 184),
    (160, 224, 224, 224, 232, 236, 236, 237),
)


def check_transforms():
    """Check all four byte programs for every possible feedback byte."""
    for f in range(256):
        state = f
        for _ in range(8):
            state = (state >> 1) ^ (0xEDB88320 if state & 1 else 0)
        for i, taps in enumerate(TAPS):
            a = f
            for tap in taps:
                a = (a >> 1) ^ (tap if a & 1 else 0)
            assert a == (state >> (8 * i)) & 255


def start(p, mask):
    p.emit(op.out(0), op.direction(mask))
    p.label("arm")
    p.emit(op.wait_pin(0, 0), op.acc_load(0), op.wait_pin(0, 1))


def phases(p, i):
    """Find the SRAM slot relative to the first rising edge of each preamble.

    A dummy store stalls s = 0..3 clocks. Another engine sends a square
    wave, independent of the packet. Two pin tests identify s. Each path
    reaches the first MAC bit on the same clock, with stores fully scheduled.
    """
    marker = (1, 3, 2)[i]
    base = 26 if i == 0 else 6
    delay(p, base - 1)
    p.emit(op.data_store(10 + i), op.wait(0))
    p.branch("jpin", "early", marker, 1)  # base+2+s, marker falls at base+4
    delay(p, 3)
    p.branch("jpin", "s3", marker, 1)  # base+6+s, rises at base+9
    p.branch("jmp", "s2")
    p.label("early")
    p.branch("jpin", "s0", marker, 1)
    p.branch("jmp", "s1")
    for s, offset in enumerate((4, 6, 10, 10)):
        p.label(f"s{s}")
        t = base + offset
        if i == 1:
            # Repeat engine 3's calibration signal 20 clocks later for engine 0.
            delay(p, 22 - t)
            for level in (1, 0, 1):
                p.emit(op.set_pin(1, level), op.wait(3))
            t = 37
        # Cycle zero is three clocks before the first MAC bit's midpoint.
        owner = (base + s - i - 317) % 4
        store = next(k for k in (2, 4, 7, 9) if k % 4 == owner)
        yield store, t


def timetable(p, instructions, first, end):
    """Emit a straight-line schedule. None denotes the return of a load."""
    t = first
    for at, word in sorted(instructions.items()):
        assert t <= at < end, (t, at, end)
        delay(p, at - t)
        if word is not None:
            p.emit(word)
        t = at + 1
    delay(p, end - t)


def low_byte(p, store, t):
    # At bit k the two Manchester half-bits are b^1 and b. Read the
    # earlier half if the matching bit of S1 is set. Both branches take
    # five clocks. The work on clocks 2 and 4 is independent of the data.
    work = {store: op.data_store(FEEDBACK), 39: op.acc_xor_rx()}
    slots = [n for n in range(store + 1, 39) if n % 5 in (2, 4) and n != 34]
    for n, tap in zip(slots, TAPS[0]):
        work[n] = op.crc_lsb(tap)
    assert len(slots) >= len(TAPS[0])

    def bit(k, suffix):
        name = f"b{store}_{k}_{suffix}"
        p.branch("jpin", name, 1, 0)
        p.emit(op.in_bit(0, right=True), work.get(5 * k + 2, op.wait(0)))
        p.branch("jmp", name + "end")
        p.label(name)
        p.emit(op.wait(0), work.get(5 * k + 2, op.wait(0)), op.in_bit(0, right=True))
        p.label(name + "end")
        if k == 6:
            p.branch("loop", f"last{store}")
        else:
            p.emit(work.get(5 * k + 4, op.wait(0)))

    delay(p, 317 - t - 3)
    p.emit(op.acc_load(0), op.count(64))
    p.branch("jmp", f"first{store}")
    p.label(f"last{store}")
    bit(7, "loop")
    p.label(f"first{store}")
    for k in range(7):
        bit(k, "loop")
    bit(7, "end")
    # Drain the pipeline with the last F. Read S1 directly without another
    # packet bit. Its XOR with T0 is the final low byte of the remainder.
    work.update({5 * k: op.in_bit(1, right=True) for k in range(8)})
    timetable(p, work, 0, 40)
    p.branch("jmp", "report")


def report(p):
    p.label("report")
    p.emit(op.rx_from_acc(), op.data_store(RESULT))
    delay(p, 70)
    for index, expected in enumerate((*GOOD, 0)):
        p.emit(
            op.data_load(RESULT + index if index < 4 else HEADER), op.skip_ne(expected)
        )
        p.branch("jmp", f"ok{index}")
        p.branch("jmp", "bad")
        p.label(f"ok{index}")
    delay(p, 182)
    p.emit(op.out(12))
    p.branch("jmp", "done")
    p.label("bad")
    delay(p, 210)
    p.emit(op.out(8))
    p.label("done")
    delay(p, 12)
    p.emit(op.out(0))
    p.branch("jmp", "arm")


def middle(p, i, store, t):
    # TX shifts out the old state while ACC computes Ti. RX collects the
    # state from the next engine. All pin reads include three clocks from
    # the driving instruction to the receiving one.
    read = store + i
    start_at, end = (-3, 36) if i == 1 else (0, 39)
    sends = range(-3, 33, 5) if i == 1 else (13, 15, 16, 17, 18, 20, 21, 22)
    first = 26 + (store + 3 - 12) % 4
    samples = (16, 18, 19, 20, 21, 23, 24, 25) if i == 1 else range(first, first + 8)
    work = {read: op.data_load(FEEDBACK), read + 1: None}
    work.update({n: op.shift(1) for n in sends})
    work.update({n: op.in_bit(2, right=True) for n in samples})
    assert len(work) == 18
    slots = [n for n in range(read + 2, end) if n not in work]
    for n, tap in zip(slots, TAPS[i]):
        work[n] = op.crc_lsb(tap)
    assert slots[7] < end - 2 and max(samples) < end - 2
    work[end - 2] = op.acc_xor_rx()
    work[end - 1] = op.tx_from_acc()
    delay(p, 317 + start_at - t - 2)
    p.emit(op.load(255), op.count(65))
    p.label(f"step{store}")
    timetable(p, work, start_at, end)
    p.branch("loop", f"step{store}")
    p.branch("jmp", "save")


def high_byte(p):
    # Check all eight synchronization octets. The first rising edge is
    # clock zero. Send the phase marker on UIO3 while checking byte zero.
    for b in range(8):
        for k in range(8):
            p.emit(op.in_bit(0, right=True))
            if k < 7:
                if b == 0 and k in (0, 1, 2):
                    p.emit(op.set_pin(1, int(k != 1)))
                    delay(p, 3)
                else:
                    delay(p, 4)
            else:
                p.emit(op.skip_ne(0xD5 if b == 7 else 0x55))
                p.branch("jmp", f"checked{b}")
                p.emit(op.acc_load(1))
                p.label(f"checked{b}")
                if b < 7:
                    delay(p, 2)
    p.emit(op.rx_from_acc(), op.load(255), op.data_store(HEADER))
    # Two copies of FF prime the pipeline. During byte n, engine 0
    # needs the state before byte n-1 to finish the update for n-1.
    # The first real F reaches the high three engines during byte 1.
    delay(p, 18)
    for _ in range(8):
        p.emit(op.shift(1))
    p.emit(op.load(255))
    delay(p, 19)
    p.emit(op.count(64))
    p.label("step")
    p.emit(op.data_load(FEEDBACK))
    for tap in TAPS[3]:
        p.emit(op.crc_lsb(tap))
    delay(p, 1)
    for _ in range(8):
        p.emit(op.shift(1))
    p.emit(op.tx_from_acc())
    delay(p, 19)
    p.branch("loop", "step")
    p.emit(op.rx_from_acc(), op.data_store(RESULT + 3))
    for i in range(4):
        p.emit(op.data_load(RESULT + i), op.copy_rx(), op.count(8))
        p.label(f"out{i}")
        p.emit(op.shift(2), op.set_pin(3, 1), op.set_pin(3, 0))
        p.branch("loop", f"out{i}")
    p.emit(op.out(0))
    p.branch("jmp", "arm")


def program(i):
    p = new()
    start(p, (12, 2, 2, 14)[i])
    if i == 3:
        high_byte(p)
    else:
        for store, t in phases(p, i):
            if i:
                middle(p, i, store, t)
            else:
                low_byte(p, store, t)
        if i:
            p.label("save")
            p.emit(op.rx_from_acc(), op.data_store(RESULT + i), op.out(0))
            p.branch("jmp", "arm")
        else:
            report(p)
    return p.finish().words


def images():
    check_transforms()
    return [program(i) for i in range(4)]
