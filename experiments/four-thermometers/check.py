# SPDX-License-Identifier: Apache-2.0
"""Four Linux thermometer guests, checked offline from pin samples and console text."""

import csv
import re
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _word(driver, mc):
    # Both registers leave three low bits for status. All inputs here
    # are exact multiples of half a degree, including the limit values.
    codes_per_degree = 2 if driver == "lm77" else 16
    return ((mc * codes_per_degree // 1000) << 3).to_bytes(2, "big", signed=True)


def _linux_mc(driver, word):
    # Linux 7.3.8, LM77_TEMP_FROM_REG and TEMP_FROM_REG. Signed C division
    # truncates toward zero at each step, unlike Python floor division.
    raw = int.from_bytes(word, "big", signed=True)
    magnitude = abs(raw) // 8
    mc = magnitude * 500 if driver == "lm77" else magnitude * 625 // 10
    return -mc if raw < 0 else mc


def _plan(driver, limits, patched):
    require(driver in ("lm77", "lm92"), f"unexpected driver {driver}")
    require(len(limits) == 4 and all(c in (-10, 10) for c in limits), "invalid limits")
    reads = (0, 3, 4, 5, 2, 0) if driver == "lm77" else (0,)
    calls = [(b"\x01", b"\x00")]
    words, values = [], []
    temperatures = [0, 0, -500, -500, 500, 500]
    for i, mc in enumerate(temperatures):
        low = 10 if i < 2 else limits[i - 2]
        regs = {2: 2, 3: 80, 4: low, 5: 64}
        data = {reg: _word(driver, c * 1000) for reg, c in regs.items()}
        if i >= 2:
            calls.append((b"\x04" + data[4], b""))
        # The tested points are well outside the hysteresis band.
        hi, lo = _word(driver, mc)
        data[0] = bytes([hi, lo | int(mc < low * 1000)])
        words.append(data[0].hex())
        values.append(mc if patched else _linux_mc(driver, data[0]))
        calls.extend((bytes([reg]), data[reg]) for reg in reads)
    summary = dict(driver=driver, limits_c=list(limits), words=words, values_mc=values,
                   temperatures_mc=temperatures, transfers=len(calls))
    return calls, summary


def predictions(drivers, limits, patched):
    """Compute pre-run expectations independently of the capture and the firmware."""
    require(len(drivers) == len(limits) == 4, "expected four lanes")
    return dict(patched=patched, lanes=[_plan(d, l, patched)[1] for d, l in zip(drivers, limits)])


def _rows(path):
    lanes = [[] for _ in range(4)]
    previous = -1
    with path.open(newline="") as file:
        reader = csv.reader(file)
        require(next(reader, None) == ["ps", "host", "drive", "pads", "oe"], "pin header")
        for ts, *fields in reader:
            t = int(ts)
            require(t >= previous and t >= 0, f"time went backwards at {t} ps")
            previous = t
            host, drive, pads, oe = (int(v, 16) for v in fields)
            require(0 <= host <= 255 and drive == 255 ^ (host & 0x55), f"host drive at {t} ps")
            require(not oe & ~0x55 and pads == host & ~oe, f"open drain at {t} ps")
            require(not drive & oe, f"two drivers on mask {drive & oe:02x} at {t} ps")
            for i, lane in enumerate(lanes):
                h, en = (host >> (2*i)) & 3, (oe >> (2*i)) & 1
                if not lane or lane[-1][1:] != (h, en):
                    require(not lane or t > lane[-1][0], f"lane {i} ambiguous edges at {t} ps")
                    lane.append((t, h, en))
    return lanes


def _segment(edges, stop):
    # One extra rise prepares a STOP or a repeated START.
    require(len(edges) >= 19 and len(edges) % 9 == 1, f"partial byte ({len(edges)} rises)")
    require(edges[-1] == (int(not stop), 0), "bad START/STOP setup")
    data = bytearray()
    for j in range(0, len(edges) - 1, 9):
        bits, ack = edges[j:j+8], edges[j+8]
        reply = j > 0 and data[0] & 1
        if reply:
            require(all(h for h, _ in bits), "controller drove read data")
            last = j + 10 == len(edges)
            require(ack == (int(last), 0), "bad controller ACK or final NACK")
        else:
            require(not any(en for _, en in bits), "target drove address or command")
            require(ack == (1, 1), "missing target ACK")
        data.append(sum((h & ~en) << (7-k) for k, (h, en) in enumerate(bits)))
    return data[0], bytes(data[1:])


def _decode(rows):
    require(rows and rows[0][1:] == (3, 0), "missing idle bus at start")
    calls, intervals, edges = [], [], []
    start = command = None
    old, old_en = 3, 0
    for t, h, en in rows:
        if h & old & 2:
            require(en == old_en, f"target changed SDA while SCL high at {t} ps")
            if (old ^ h) & 1:
                stop = h == 3
                if start is None:
                    require(not stop, f"stray STOP at {t} ps")
                    start = t
                else:
                    addr, data = _segment(edges, stop)
                    edges.clear()
                    if command is None:
                        require(addr == 0x90, f"expected 0x48 write, got {addr:02x}")
                        command, reply = data, b""
                    else:
                        require(addr == 0x91 and stop, f"expected 0x48 read and STOP, got {addr:02x}")
                        reply = data
                    if stop:
                        calls.append((command, reply))
                        intervals.append((start, t))
                        start = command = None
        elif h & 2:
            edges.append((h & 1, en))
        require(start is not None or (h, en) == (3, 0), f"drive outside transfer at {t} ps")
        old, old_en = h, en
    require(start is None and calls, "empty or truncated capture")
    return calls, intervals


def _console(path, driver, limits):
    log = path.read_text(errors="replace")
    markers = [line.strip() for line in log.splitlines() if line.strip().startswith("MATRIX_")]
    require(not any("ERROR" in s or re.search(r"\berrno=(?!0\b)", s) for s in markers),
            "guest reported an error")
    require(all(s == "MATRIX_ATTRIBUTE temp1_input" for s in markers
                if s.startswith("MATRIX_ATTRIBUTE")), "wrong hwmon attribute")
    records = [s for s in markers if s.startswith(
        ("MATRIX_DRIVER", "MATRIX_SAMPLE", "MATRIX_LIMIT", "MATRIX_GUEST_EXIT"))]
    require(len(records) == 12 and records[0] == f"MATRIX_DRIVER {driver}"
            and records[-1] == "MATRIX_GUEST_EXIT 0", f"unexpected guest records {records}")
    values = []
    phases = iter(records[1:-1])
    for i in range(1, 7):
        if i >= 3:
            limit = next(phases)
            require(limit == f"MATRIX_LIMIT {i} value={limits[i-3] * 1000}",
                    f"unexpected limit {limit!r}")
        record = next(phases)
        m = re.fullmatch(rf"MATRIX_SAMPLE {i} errno=0 value=(-?\d+) ms=\d+", record)
        require(m, f"unexpected sample {record!r}")
        values.append(int(m[1]))
    return values


def check(folder, drivers, limits, patched):
    """Reject any discrepancy. Return a JSON-friendly summary of the verified run."""
    folder = Path(folder)
    expected = predictions(drivers, limits, patched)
    events = []
    for i, rows in enumerate(_rows(folder / "pins.csv")):
        driver = drivers[i]
        try:
            calls, intervals = _decode(rows)
            plan, summary = _plan(driver, limits[i], patched)
            require(len(calls) == len(plan), f"got {len(calls)} transfers, expected {len(plan)}")
            for n, ((tx, rx), (p, q)) in enumerate(zip(calls, plan), 1):
                require((tx, rx) == (p, q), f"transfer {n} got {tx.hex()}/{rx.hex()}, "
                        f"expected {p.hex()}/{q.hex()}")
            values = _console(folder / f"lane{i}" / "linux-console.log", driver, limits[i])
            require(values == summary["values_mc"], f"got {values} mC, expected {summary['values_mc']}")
            for start, stop in intervals:
                events.extend([(start, 1), (stop, -1)])
        except ValueError as exc:
            raise ValueError(f"lane {i} {driver}: {exc}") from exc
    previous = active = overlap = 0
    for t, delta in sorted(events):
        if active == 4:
            overlap += t - previous
        active += delta
        previous = t
    require(overlap > 0, "no simultaneous four-lane transfers")
    return dict(**expected, overlap_ps=overlap, transfers=len(events)//2)
