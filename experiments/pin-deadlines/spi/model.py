# SPDX-License-Identifier: Apache-2.0
"""One mode-0 CRC frame, expressed in integer ps relative to the reference clk rise."""
from bisect import bisect_right
from typing import NamedTuple

from sources import require

TICK = 20_000
WIRE = 10_000
LEAD = 1_600_000
HALF = 190_000
LIMIT = 50_000


class Inputs(NamedTuple):
    # Time from a host transition to its effective first capture threshold.
    select: int = WIRE
    rise: int = WIRE
    fall: int = WIRE
    one: int = WIRE
    zero: int = WIRE


class Outputs(NamedTuple):
    # Time from the core clock at the top level to a remote MISO transition.
    enable: int = WIRE
    rise: int = WIRE
    fall: int = WIRE
    release: int = WIRE


class Shift(NamedTuple):
    pc: int
    visible: int
    poll: int
    launch: int
    bit: str


class Frame(NamedTuple):
    enable: int
    shifts: tuple
    release: int

    def changes(self, delays):
        """Only changes incur a fresh setup deadline. Repeated bits retain their age."""
        events = [(self.enable + delays.enable, "0")]
        for s in self.shifts:
            if s.bit != events[-1][1]:
                events.append((s.launch + (delays.rise if s.bit == "1" else delays.fall), s.bit))
        events.append((self.release + delays.release, "z"))
        return events


class Grade(NamedTuple):
    setup: tuple
    hold: tuple

    def passes(self):
        return min(self.setup + self.hold) >= LIMIT


def crc(byte):
    """Independent MSB-first division. Firmware instead uses right shifts and 0xe0."""
    for _ in range(8):
        byte = (byte << 1 & 255) ^ (7 if byte & 128 else 0)
    return f"{byte:08b}"


def grade(changes, phase, byte, half=HALF):
    times = [t for t, _ in changes]
    require(all(a < b for a, b in zip(times, times[1:])), "unordered changes")
    setup, hold = [], []
    for i, bit in enumerate(crc(byte)):
        sample = phase + 1 + LEAD + (16 + 2 * i) * half
        k = bisect_right(times, sample)
        require(0 < k < len(changes) and changes[k-1][1] == bit, "wrong CRC or undriven")
        setup.append(sample - times[k-1])
        hold.append(times[k] - sample)
    return Grade(tuple(setup), tuple(hold))


def visible(t):
    # First capturing edge, then two more edges before an instruction can use it.
    return ((t + TICK - 1) // TICK + 2) * TICK


def branch(word):
    """Decode JPIN pin, level and split 9-bit PC from src/flex_core.v."""
    require(word >> 12 == 12, "expected JPIN")
    arg = word & 4095
    return (arg >> 6) & 3, (arg >> 8) & 1, (arg >> 9 << 6) | (arg & 63)


def poll_sites(words):
    """Check each SHIFT site's two-cycle loop, exit path and deselect target."""
    sites = []
    for pc, word in enumerate(words):
        if word == 0x5001:
            require(pc >= 3 and branch(words[pc-3]) == branch(words[pc-1]) == (3, 1, 0)
                    and branch(words[pc-2]) == (2, 1, pc-3), "unexpected reply poll")
            sites.append((pc-2, pc))
    require(len(sites) == 2, "missing reply site")
    return sites


def schedule(words):
    """Count the optional XOR path and spacing between first and second poll sites."""
    costs = []
    for i, w in enumerate(words):
        if w == 0x4500:
            pin, level, target = branch(words[i-1])
            require((pin, level) == (0, 0) and words[target] == 0x48E0 and
                    all(branch(x) == (3, 1, 0) for x in words[i+1:target]), "unexpected XOR path")
            costs.append(target-i)
    require(len(costs) == 8 and len(set(costs)) == 1, "inconsistent request paths")
    (first, _), (second, _) = poll_sites(words)
    return costs[0], second-first


def execute(words, phase, byte, inputs=Inputs(), half=HALF):
    """Run the restricted program to MISO release. CS stays low for the full frame."""
    require(0 <= phase < TICK and 0 <= byte < 256, "bad frame")
    start = phase + 1
    first = start + LEAD
    select = visible(start + inputs.select)
    clk = [visible(first + i * half + (inputs.fall if i % 2 else inputs.rise))
           for i in range(32)]
    bits = f"{byte:08b}0"
    data = [visible((start if i == 0 else first + (2*i-1)*half) +
                    (inputs.one if bit == "1" else inputs.zero))
            for i, bit in enumerate(bits)]
    pc = acc = rx = tx = count = 0
    enable = poll = None
    shifts = []
    # Start at PC 0 in idle, with ample time for WAIT CS-high before selection.
    for t in range(-5*TICK, first + 32*half, TICK):
        require(0 <= pc < len(words), "invalid PC")
        w = words[pc]
        op, arg = divmod(w, 4096)
        dest = pc + 1
        if op == 12:
            pin, level, target = branch(w)
            if pin == 2:
                val = bisect_right(clk, t) % 2
                if level and val == 0:
                    poll = t
            elif pin == 3:
                val = int(t < select)
            else:
                require(pin == 0 and t >= data[0], "unexpected input")
                val = int(bits[bisect_right(data, t) - 1])
            if val == level:
                dest = target
        elif w in (0x8007, 0x8003):
            if int(t < select) != (arg >> 2):
                dest = pc
        elif w >> 8 == 0x44:
            acc = w & 255
        elif w == 0x4A00:
            rx = acc
        elif w == 0x4500:
            acc ^= rx
        elif w >> 8 == 0x48:
            acc = (acc >> 1) ^ ((w & 255) if acc & 1 else 0)
        elif w == 0x4900:
            tx = acc
        elif w == 0xB002:
            enable = t
        elif w == 0x5001:
            require(enable is not None and len(shifts) < 8, "unexpected SHIFT")
            ready = clk[15 + 2*len(shifts)]
            require(poll in (ready, ready + TICK) and t == poll + 2*TICK, "late or absent poll")
            shifts.append(Shift(pc, ready, poll, t, str(tx & 1)))
            tx >>= 1
        elif op == 6 and 0 < arg <= 255:
            count = arg
        elif op == 7 and count > 0:
            count -= 1
            if count:
                dest = arg
        elif w == 0xF009:
            require(len(shifts) == 8 and "".join(s.bit for s in shifts) == crc(byte), "wrong CRC")
            return Frame(enable, tuple(shifts), t)
        elif w not in (0xB000, 0x1000, 0xE000, 0xE800):
            raise ValueError(f"unsupported word {w:04x} at {pc}")
        pc = dest
    raise ValueError("no release during selection")
