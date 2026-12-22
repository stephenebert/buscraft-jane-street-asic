"""One host transaction per call. No loader operations or simulator dependencies.

Times are integer picoseconds from the caller's chosen start. Host vector
[3:0] = {TMS/CS, TDI/DI, 0, TCK/SK}. Bit 1 is reserved for the target.
"""
import json
from pathlib import Path


def _frame(name, x, period_ps):
    if type(x) is not int or not 0 <= x <= 255:
        raise ValueError("expected one byte")
    if type(period_ps) is not int or period_ps <= 0 or period_ps % 2:
        raise ValueError("period_ps must be a positive even integer")
    image = json.loads(Path(__file__).with_name("images.json").read_text())[name]
    return dict(events=[(0, 0)], checks=[], bits=[], pcs=image["pcs"])


def jtag(x, *, period_ps=2_000_000):
    """Reset, select IR=2, write x to USER, then scan x out LSB first."""
    f = _frame("jtag", x, period_ps)
    t, half = period_ps, period_ps // 2

    def clock(tms, tdi=0, tdo=None, read=False):
        nonlocal t
        pins = tms << 3 | tdi << 2
        f["events"].extend(((t, pins), (t + half, pins | 1)))
        f["checks"].append((t + half, int(tdo is not None), tdo))
        if read:
            f["bits"].append((t, t + half, tdo))
        t += period_ps

    for _ in range(6):
        clock(1)
    clock(0)  # Run-Test/Idle
    for width, tx, rx, is_read in ((4, 2, 1, False), (8, x, 0, False), (8, 0, x, True)):
        clock(1)  # Select-DR
        if width == 4:
            clock(1)  # Select-IR
        clock(0)  # Capture
        clock(0)  # Enter Shift. The next fall launches the first bit.
        for i in range(width):
            clock(int(i == width - 1), tx >> i & 1, rx >> i & 1, is_read)
        clock(1)  # Update
        clock(0)  # Run-Test/Idle
    f["events"].append((t, 0))
    f["checks"].append((t + half, 0, None))
    f["duration_ps"] = t + period_ps
    return f


def microwire(x, *, period_ps=1_000_000):
    """Write x to x8 address 0x12, deselect, then read dummy zero and x."""
    f = _frame("microwire", x, period_ps)
    t, half = period_ps, period_ps // 2
    for read in (False, True):
        # The host sets DI while SK is low. The dummy is valid at the
        # falling edge after the final address bit, before the data clocks.
        command = "1" + ("10" if read else "01") + "0010010"
        payload = "00000000" if read else f"{x:08b}"
        for i, bit in enumerate(command + payload):
            pins = 8 | int(bit) << 2
            f["events"].extend(((t, pins), (t + half, pins | 1)))
            t += period_ps
            do = None
            if read and i == len(command) - 1:
                do = 0
            if read and i >= len(command):
                do = x >> (7 - (i - len(command))) & 1
                f["bits"].append((t - half, t, do))
            f["checks"].append((t, int(do is not None), do))
        f["events"].extend(((t, 8), (t + half, 0)))  # SK low, then deselect.
        f["checks"].append((t + period_ps, 0, None))
        t += 2 * period_ps
    f["duration_ps"] = t
    return f
