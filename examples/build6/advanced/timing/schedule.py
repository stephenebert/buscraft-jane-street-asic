# SPDX-License-Identifier: Apache-2.0
"""Move the existing three host streams independently, without changing any bit widths."""
from pathlib import Path
from tempfile import TemporaryDirectory
from examples.build6.advanced.stimulus import write

# Picoseconds in order CAN, LIN, SMBus. Positive values delay the original stream.
SHIFTS = {
    "aligned": (0, 0, 0),
    "fine-a": (3125, 9375, 18750),
    "fine-b": (21875, 15625, 6250),
    "can-first": (-125003125, 20006250, 40009375),
    "lin-late": (25009375, 35018750, -15003125),
    "smb-late": (-30018750, -19993750, 137521875),
}
DURATION = 452000 * 25000


def streams():
    with TemporaryDirectory() as work:
        path = Path(work) / "original.txt"
        write(path)
        rows = path.read_text().splitlines()
    previous, t = 255, 0
    transitions = []
    for row in rows:
        cycles, raw = row.split()
        current = int(raw, 16)
        change = previous ^ current
        if change:
            transitions.append((t, change))
        previous = current
        t += int(cycles) * 25000
    if t != DURATION or previous != 255:
        raise ValueError("original timing or idle level changed")
    return transitions


def events(transitions, name):
    toggles = {}
    for at, change in transitions:
        if change & 0x1e:
            raise ValueError("host drove a loopback")
        for mask, shift in zip((0x01, 0x20, 0xc0), SHIFTS[name]):
            if change & mask:
                t = at + shift
                if not 0 < t < DURATION:
                    raise ValueError("shift outside capture")
                toggles[t] = toggles.get(t, 0) ^ (change & mask)
    host = 255
    yield 0, host
    for t in sorted(toggles):
        host ^= toggles[t]
        yield t, host
    yield DURATION, host
