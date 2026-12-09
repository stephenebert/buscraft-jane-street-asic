# SPDX-License-Identifier: Apache-2.0
"""Recover a four-byte SPI exchange from public pins, without the firmware or target.

All times are integer picoseconds. Sample on the specified clock edge, even if
the target drove late. Report those transitions independently of the payload.
"""

from bisect import bisect_right
from collections import Counter
import csv
from typing import NamedTuple


MOSI, MISO, SCK, CS = 1, 2, 4, 8
OUTPUTS = MOSI | SCK | CS


class Row(NamedTuple):
    ps: int
    host: int
    drive: int
    pads: int
    oe: int


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    with path.open(newline="") as f:
        records = csv.reader(f)
        require(next(records, []) == ["ps", "host", "drive", "pads", "oe"], "CSV header")
        return [Row(int(t), *(int(x, 16) for x in (h, d, p, e))) for t, h, d, p, e in records]


def bounds(items):
    return [min(items), max(items)]


def transitions(rows, pin, field="pads"):
    return [b.ps for a, b in zip(rows, rows[1:]) if (getattr(a, field) ^ getattr(b, field)) & pin]


def analyze(rows, mode):
    require(mode in range(4), "SPI mode")
    cpol, cpha = mode >> 1, mode & 1
    idle = 0xFA | (cpol << 2)
    require(rows and rows[0] == Row(0, idle, 0, idle, 0), "initial levels")
    require(rows[-1].ps == 16_000_000, "capture length")
    prior = -1
    for i, (t, host, drive, pads, oe) in enumerate(rows):
        require(t >= prior and all(0 <= x <= 255 for x in (host, drive, pads, oe)), "pin row")
        require(not drive & oe and not (pads ^ host) & ~oe, "collision or unresolved input")
        require(host | MISO == idle and drive in (0, MISO), "unexpected peer signal")
        require(drive or host == idle, "undriven MISO must follow the passive level")
        require(not oe & ~OUTPUTS, "unexpected controller output")
        if i and (rows[i - 1].pads ^ pads) & SCK:
            require(
                rows[i - 1].pads ^ pads == SCK and rows[i - 1].drive == drive,
                "clock coincident with data or select",
            )
        require(pads & CS or oe == OUTPUTS, "controller released a selected pin")
        if t == prior:
            # In phase 1, the target and controller can launch in separate
            # simulator delta cycles at the same picosecond. Check both rows.
            # Never collapse a clock edge or a pulse on the same data pin.
            require(i >= 2, "duplicate initial state")
            a, b = rows[i - 2 : i]
            require(
                a.ps < t
                and a.oe == b.oe == oe == OUTPUTS
                and not pads & CS
                and {(a.pads ^ b.pads), (b.pads ^ pads)} == {MISO, MOSI},
                "ambiguous simultaneous transitions",
            )
        prior = t

    selects = transitions(rows, CS)
    require(len(selects) == 2 and rows[-1].pads & CS, "one complete selection")
    start, stop = selects
    ownership = transitions(rows, MISO, "drive")
    require(
        len(ownership) == 2 and start < ownership[0] < stop < ownership[1],
        "MISO ownership",
    )
    edges = transitions(rows, SCK)
    require(len(edges) == 64 and start < edges[0] and edges[-1] < stop, "32 selected clocks")
    times = [r.ps for r in rows]

    def at(t):
        return rows[bisect_right(times, t) - 1]

    for t in (start, stop):
        require(bool(at(t).pads & SCK) == bool(cpol), "clock idle polarity")
    leading, trailing = edges[::2], edges[1::2]
    samples = trailing if cpha else leading
    launches = leading if cpha else [start, *trailing[:-1]]
    # A rising and a falling path can have different delays. Compare like edges.
    for ticks in (leading, trailing):
        for i, (a, b) in enumerate(zip(ticks, ticks[1:]), 1):
            if i % 8:
                require(b - a == 400_000, "within-byte SCK period")
            else:
                require(b - a > 400_000, "missing interbyte gap")
    active = [b - a for a, b in zip(leading, trailing)]
    quiet = [b - a for a, b in zip(trailing, leading[1:])]
    periods = [b - a for a, b in zip(samples, samples[1:])]
    ordinary = Counter(dt for i, dt in enumerate(periods, 1) if i % 8)

    def word(pin, delay=0):
        bits = [int(bool(at(t + delay).pads & pin)) for t in samples]
        return " ".join(
            f"{sum(bit << (7 - j) for j, bit in enumerate(bits[i : i + 8])):02X}"
            for i in range(0, 32, 8)
        )

    def distances(changes):
        # Values unchanged for multiple bits may be stable much longer than
        # one bit. Bound the first and last interval by chip select.
        points = [start, *changes, stop]
        setup = [t - points[bisect_right(points, t) - 1] for t in samples]
        hold = [points[bisect_right(points, t)] - t for t in samples]
        return min(setup), min(hold)

    tx = [t for t in transitions(rows, MOSI) if start < t < stop]
    for t in tx:
        require(any(a <= t < b for a, b in zip(launches, samples)), "MOSI outside launch window")
    require(all(sum(a <= t < b for t in tx) <= 1 for a, b in zip(launches, samples)), "MOSI glitch")
    # A transition from floating to driven matters even if the level stayed high.
    rx = sorted({ownership[0], *(t for t in transitions(rows, MISO) if start < t < stop)})
    outside = []
    for t in rx:
        if not any(a <= t < b for a, b in zip(launches, samples)):
            i = bisect_right(samples, t) - 1
            outside.append([i, t - samples[i] if i >= 0 else t - start])
    tx_setup, tx_hold = distances(tx)
    rx_setup, rx_hold = distances(rx)
    return dict(
        cpol=cpol,
        cpha=cpha,
        clocks=len(samples),
        mosi=word(MOSI),
        miso=word(MISO),
        miso_plus_140ns=word(MISO, 140_000),
        cs_low_ps=stop - start,
        cs_to_first_edge_ps=edges[0] - start,
        last_edge_to_cs_ps=stop - edges[-1],
        period_counts_ps={str(k): v for k, v in sorted(ordinary.items())},
        interbyte_periods_ps=periods[7::8],
        active_half_ps=bounds(active),
        idle_half_ps=bounds([dt for i, dt in enumerate(quiet, 1) if i % 8]),
        interbyte_idle_ps=quiet[7::8],
        mosi_setup_ps=tx_setup,
        mosi_hold_ps=tx_hold,
        miso_setup_ps=rx_setup,
        miso_hold_ps=rx_hold,
        miso_outside_launch_ps=outside,
        undriven_samples=[i for i, t in enumerate(samples) if not at(t).drive & MISO],
    )


def decode(path, mode):
    return analyze(read(path), mode)


def controls(path, mode):
    """Reject broken traces structurally and valid-looking payload changes by value."""
    rows = read(path)
    original = analyze(rows, mode)
    rejected = []

    def reject(name, modified, field=None):
        try:
            actual = analyze(modified, mode)
        except ValueError:
            if field is not None:
                raise  # Payload changes must still form a valid electrical trace.
        else:
            require(field is not None and actual[field] != original[field], f"accepted {name}")
        rejected.append(name)

    reject("missing_select", [r._replace(pads=r.pads | CS) for r in rows])
    reject("wrong_idle", [r._replace(host=r.host ^ SCK, pads=r.pads ^ SCK) for r in rows])
    edges = transitions(rows, SCK)
    reject(
        "lost_clock",
        [r._replace(pads=r.pads ^ SCK) if edges[2] <= r.ps < edges[3] else r for r in rows],
    )
    reject("shifted_clock", [r._replace(ps=r.ps + 1) if r.ps == edges[2] else r for r in rows])
    reject("collision", [r._replace(drive=r.drive | MOSI) if r.ps == edges[3] else r for r in rows])
    reject(
        "mosi_value", [r._replace(pads=r.pads ^ MOSI) if r.oe & MOSI else r for r in rows], "mosi"
    )
    reject(
        "miso_value",
        [r._replace(host=r.host ^ MISO, pads=r.pads ^ MISO) if r.drive & MISO else r for r in rows],
        "miso",
    )
    return rejected
