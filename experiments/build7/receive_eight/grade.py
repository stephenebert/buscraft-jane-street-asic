"""Read a diagnostic report directly from the captured pins, independently of its firmware."""
import csv
from bisect import bisect_right
from pathlib import Path


def read_trace(path):
    with Path(path).open() as src:
        return [(int(r["ns"]), int(r["host"], 16), int(r["drive"], 16),
                 int(r["pads"], 16), int(r["oe"], 16), int(r["out"], 16))
                for r in csv.DictReader(src)]


def decode_reports(rows, pad=3):
    if not rows or rows[0][0] != 0:
        raise ValueError("missing time-zero sample")
    mask = 1 << pad
    times = [r[0] for r in rows]
    if times != sorted(times):
        raise ValueError("capture time went backwards")
    for ns, host, drive, pads, oe, out in rows:
        if oe & ~mask:
            raise ValueError(f"unexpected DUT output enables {oe:02x} at {ns} ns")
        if drive & oe:
            raise ValueError(f"peer/DUT drive overlap at {ns} ns")
        if (pads ^ out) & oe or (pads ^ host) & drive:
            raise ValueError(f"inconsistent resolved pin at {ns} ns")
    def state(ns):
        return rows[bisect_right(times, ns) - 1]
    reports = []
    busy_until = 0
    previous = 1
    for idx, (ns, _, _, pads, oe, _) in enumerate(rows):
        level = int(bool(pads & mask))
        start = previous and not level and ns >= busy_until
        previous = level
        if not start:
            continue
        end = ns + 10_000
        if end > times[-1]:
            raise ValueError(f"incomplete UART report at {ns} ns")
        # Examine every pin transition inside all ten cells. Permit two 20 ns
        # clocks of displacement around nominal edges; require continuous drive.
        if not oe & mask:
            raise ValueError(f"undriven start at {ns} ns")
        for row in rows[idx + 1:bisect_right(times, end - 41)]:
            if not row[4] & mask:
                raise ValueError(f"released diagnostic report at {row[0]} ns")
        cells = []
        for cell in range(10):
            lo = ns + cell * 1000 + 40
            hi = ns + (cell + 1) * 1000 - 40
            level_at_center = int(bool(state((lo + hi)//2)[3] & mask))
            if int(bool(state(lo)[3] & mask)) != level_at_center:
                raise ValueError(f"unstable cell at {lo} ns")
            for row in rows[bisect_right(times, lo):bisect_right(times, hi)]:
                if int(bool(row[3] & mask)) != level_at_center:
                    raise ValueError(f"transition inside cell at {row[0]} ns")
            cells.append(level_at_center)
        if cells[0] != 0 or cells[-1] != 1:
            raise ValueError(f"invalid UART framing at {ns} ns")
        byte = sum(bit << i for i, bit in enumerate(cells[1:9]))
        reports.append({"ns": ns, "value": byte})
        busy_until = end - 40
    return reports


def score(rows, windows, pad=3):
    """Windows are inclusive start-time limits in ns for the three good reports."""
    reports = decode_reports(rows, pad)
    if len(reports) != len(windows):
        raise ValueError(f"expected {len(windows)} reports, observed {reports}")
    for report, window in zip(reports, windows):
        if (report["value"] != window["value"]
                or not window["first_ns"] <= report["ns"] <= window["last_ns"]):
            raise ValueError(f"reported {report}, expected {window}")
    return reports
