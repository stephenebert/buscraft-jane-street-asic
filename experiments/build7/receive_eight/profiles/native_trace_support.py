"""Audit the complete external drive schedule and the digital return lines."""
from bisect import bisect_right


class PinTrace:
    def __init__(self, rows, points, allowed_mask):
        self.rows = rows
        self.times = [row[0] for row in rows]
        if not rows or self.times[0] != 0 or self.times != sorted(self.times):
            raise ValueError("missing or unordered capture")
        if points[-1][0] * 20 != self.times[-1]:
            raise ValueError("capture and request do not end together")
        expected = []
        for t, level, drive in points:
            if not expected or (level, drive) != expected[-1][1:]:
                expected.append((t*20, level, drive))
        actual = []
        for ns, level, drive, pads, oe, out in rows:
            if (oe & ~allowed_mask or oe & drive or
                    (out ^ pads) & oe or (level ^ pads) & ~oe & 255):
                raise ValueError(f"unexpected bus ownership or levels at {ns} ns")
            if not actual or (level, drive) != actual[-1][1:]:
                actual.append((ns, level, drive))
        if actual != expected:
            raise ValueError("observed peer stimulus differs from registered transaction")

    def state(self, ns):
        if not 0 <= ns <= self.times[-1]:
            raise ValueError("sample outside trace")
        return self.rows[bisect_right(self.times, ns)-1]

    def within(self, start_ns, stop_ns):
        """State at window start and subsequent states strictly before its end."""
        yield self.state(start_ns)
        lo = bisect_right(self.times, start_ns)
        hi = bisect_right(self.times, stop_ns-1)
        yield from self.rows[lo:hi]


def ideal_trace(points, changes):
    """Build an ideal pin recording only for checking the external scorer."""
    events = {}
    for cycle, host, drive in points:
        events.setdefault(20*cycle, {})["host"] = (host, drive)
    for ns, out, oe in changes:
        events.setdefault(ns, {})["dut"] = (out, oe)
    host, drive, out, oe = 255, 0, 0, 0
    rows = []
    for ns, fields in sorted(events.items()):
        host, drive = fields.get("host", (host, drive))
        out, oe = fields.get("dut", (out, oe))
        rows.append((ns, host, drive, (host & ~oe) | (oe & out), oe, out))
    return rows


def controls(check, rows, meta, wrong):
    check(rows, meta)
    mutants = [
        (rows, wrong(meta)),
        ([(t, h, d, h, 0, o) for t, h, d, p, e, o in rows], meta),
    ]
    for changed_rows, changed_meta in mutants:
        try:
            check(changed_rows, changed_meta)
        except ValueError:
            continue
        raise AssertionError("native scorer accepted a negative control")
