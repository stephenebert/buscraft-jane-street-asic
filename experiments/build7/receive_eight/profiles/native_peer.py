"""Digital peer for native replies. Durations are whole 50 MHz system clocks."""
from bisect import bisect_right


def bits(value, width, lsb=False):
    if not 0 <= value < 1 << width:
        raise ValueError("field does not fit")
    order = range(width) if lsb else reversed(range(width))
    return [(value >> i) & 1 for i in order]


class Peer:
    def __init__(self, idle=255, drive=0):
        self.level = idle
        self.drive = drive
        self.cycle = 0
        self.events = [(0, idle, drive)]
        self.samples = []

    def set(self, level, drive):
        if not (0 <= level <= 255 and 0 <= drive <= 255):
            raise ValueError("invalid external driver")
        if (level, drive) != (self.level, self.drive):
            row = (self.cycle, level, drive)
            if self.events[-1][0] == self.cycle:
                self.events[-1] = row
            else:
                self.events.append(row)
            self.level, self.drive = level, drive

    def wait(self, cycles):
        if type(cycles) is not int or cycles <= 0:
            raise ValueError("invalid wire duration")
        self.cycle += cycles

    def hold(self, cycles, level, drive):
        self.set(level, drive)
        self.wait(cycles)

    def finish(self, tail):
        self.wait(tail)
        self.events.append((self.cycle, self.level, self.drive))
        return self.events


def line_state(rows, times, ns):
    if not times[0] <= ns <= times[-1]:
        raise ValueError("sample outside captured trace")
    return rows[bisect_right(times, ns) - 1]


def verify_ownership(rows):
    """The undriven resolved wires must equal the peer's specified pulls."""
    for t, host, drive, pads, oe, *_out in rows:
        if oe & drive:
            raise ValueError(f"contention at {t} ns")
        if ((host ^ pads) & ~oe):
            raise ValueError(f"undriven wire mismatch at {t} ns")


def finite_field_samples(rows, samples, *, origin_ns=0):
    """Sample the DUT's response level AND drive enable at fixed peer strobes."""
    verify_ownership(rows)
    times = [r[0] for r in rows]
    observed = []
    for cycle, pad, expected_oe in samples:
        t = origin_ns + 20 * cycle
        _, _, _, pads, oe, *_out = line_state(rows, times, t)
        if bool(oe & (1 << pad)) != bool(expected_oe):
            raise ValueError(f"incorrect DUT ownership of pad {pad} at {t} ns")
        observed.append((pads >> pad) & 1)
    return observed
