# SPDX-License-Identifier: Apache-2.0
"""Audit a combined Fast-mode transaction using only public pin and loader logs.

Timing bounds are the digital subset of NXP UM10204 Table 11. Ideal wired-AND
levels cannot establish analog rise/fall times, threshold crossings or loading.
One transaction per recording leaves no STOP-to-next-START interval to grade.
"""

from collections import Counter
from decimal import Decimal
from pathlib import Path

from ..i2c_controller.decode import Row, parse, readback, require

SDA, SCL = 1, 2
WRITE = [(0x90, 0), (0x12, 0)]
GOOD = [WRITE, [(0x91, 0), (0x69, 0), (0xA3, 0), (0x5C, 1)]]
# Expected byte and ninth wire bit, independent of how firmware was assembled.
EXPECTED = {
    "combined": GOOD,
    "stretched": GOOD,
    "alternate": [WRITE, [(0x91, 0), (0, 0), (0xFF, 0), (0x87, 1)]],
    "nack_address": [[(0x90, 1)]],
    "nack_data": [[(0x90, 0), (0x12, 1)]],
    "nack_restart": [WRITE, [(0x91, 1)]],
}


def bounds(values):
    return [min(values), max(values)]


def scan(rows, terminal):
    """Find START, repeated START and STOP. Check even masked drive changes."""
    require(rows and rows[0] == Row(0, 255, 0, 255, 0, 1), "initial state")
    events = []
    ended = None
    for i, (a, b) in enumerate(zip(rows, rows[1:]), 1):
        require(b.ns > a.ns, "nonmonotone time")
        require(
            0 <= b.oe <= 3
            and 0 <= b.drive <= 3
            and b.host == 255 ^ b.drive
            and b.pads == b.host & ~b.oe,
            "invalid open-drain bus",
        )
        if a.status != b.status:
            require(ended is None and b.status == terminal, "unexpected engine status")
            ended = b.ns
        if ended is not None:
            require(b.pads == 255, "bus active after terminal status")
        edge = a.pads ^ b.pads
        require(edge != 3, "coincident clock and data")
        if edge == SCL:
            require(events and events[-1][0] != "P", "clock outside transaction")
            require(not ((a.oe ^ b.oe | a.drive ^ b.drive) & SDA), "SDA drive at clock edge")
        elif a.pads & SCL:
            if edge == SDA:
                require(not (a.drive | b.drive) and not ended, "unexpected bus condition")
                events.append(("P" if b.pads & SDA else "S", i))
            else:
                require((a.drive, a.oe) == (b.drive, b.oe), "masked drive change on SCL high")
    require(
        ended is not None and events and events[-1][0] == "P" and rows[events[-1][1]].ns < ended,
        "missing STOP before terminal status",
    )
    return events, ended


def check(rows, loader, case):
    fault = case.startswith("nack_")
    events, ended = scan(rows, 4 if fault else 3)
    require([k for k, _ in events] == ["S"] * len(EXPECTED[case]) + ["P"], "START/STOP order")
    periods, lows, highs, setups, holds, delimiters = [], [], [], [], [], []
    rises = []
    valid = {"data": [], "ack": []}
    stretch = []
    messages = []
    for g, ((_, first), (kind, last)) in enumerate(zip(events, events[1:])):
        edges = [i for i in range(first + 1, last) if (rows[i].pads ^ rows[i - 1].pads) & SCL]
        # The last rising edge prepares a repeated START or STOP and carries no bit.
        require(len(edges) >= 20 and (len(edges) - 2) % 18 == 0, "incomplete byte or delimiter")
        holds.append(rows[edges[0]].ns - rows[first].ns)
        require(holds[-1] >= 600, "START hold")
        group = []
        previous = None
        for j, (down, up) in enumerate(zip(edges[::2], edges[1::2])):
            fall, rise = rows[down], rows[up]
            require(fall.oe & SCL and not fall.drive & SCL and rise.pads & SCL, "SCL owner")
            low = rise.ns - fall.ns
            require(low >= 1300, "SCL low")
            phase = rows[down : up + 1]
            released = [b.ns for a, b in zip(phase, phase[1:]) if (a.oe ^ b.oe) & SCL]
            require(len(released) == 1, "controller toggled SCL while stretched")
            peer_edges = [b.ns for a, b in zip(phase, phase[1:]) if (a.drive ^ b.drive) & SCL]
            if peer_edges:
                require(
                    g == 1
                    and j == 9
                    and len(peer_edges) == 2
                    and peer_edges[0] < released[0] < peer_edges[1] == rise.ns
                    and peer_edges[1] - peer_edges[0] == 15500,
                    "stretch placement or duration",
                )
                stretch.append(rise.ns - released[0])
            rises.append(rise.ns)
            if up == edges[-1]:
                require(not rise.drive and rise.oe == int(kind == "P"), "Sr or STOP ownership")
                setup = rows[last].ns - rise.ns
                require(setup >= 600, "Sr or STOP setup")
                delimiters.append(setup)
                continue

            high = rows[edges[2 * j + 2]].ns - rise.ns
            require(high >= 600, "SCL high")
            if not peer_edges:
                lows.append(low)
                highs.append(high)
                if previous is not None:
                    periods.append(rise.ns - previous)
            previous = rise.ns
            pos = j % 9
            source_target = bool(group and group[0][0] & 1) ^ (pos == 8)
            require(not (rise.oe if source_target else rise.drive) & SDA, "wrong SDA owner")
            # Include changes hidden by the other side, and use the latest
            # drive change even when the resulting SDA level stays constant.
            changed = [
                b.ns for a, b in zip(phase, phase[1:]) if (a.drive ^ b.drive | a.oe ^ b.oe) & SDA
            ]
            last_change = max(changed, default=fall.ns)
            setups.append(rise.ns - last_change)
            require(setups[-1] >= 100, "SDA setup")
            if not peer_edges:
                valid["ack" if pos == 8 else "data"].append(last_change - fall.ns)
                require(last_change - fall.ns <= 900, "data or ACK valid late")
            if pos == 0:
                value = 0
            if pos == 8:
                group.append((value, rise.pads & SDA))
            else:
                value = (value << 1) | (rise.pads & SDA)
        messages.append(group)

    require(bool(stretch) == (case == "stretched"), "unexpected or absent clock stretch")
    require(messages == EXPECTED[case], "wire bytes or ACKs")
    expected = [v for group in messages if group[0][0] & 1 for v, _ in group[1:]]
    rx = readback(loader, rows[-1].ns, fault, expected)
    starts = [rows[i].ns for k, i in events if k == "S"]
    stop = rows[events[-1][1]].ns
    # Audit every adjacent rise, including the extra pulses for Sr and STOP.
    # Report rather than suppress a short period in an overspeed experiment.
    intervals = [b - a for a, b in zip(rises, rises[1:])]
    short = [t for t in intervals if t < 2500]
    return dict(
        wire=[" ".join(f"{v:02X}{'N' if bit else 'A'}" for v, bit in group) for group in messages],
        starts_ns=starts,
        stop_ns=stop,
        elapsed_ns=stop - starts[0],
        terminal_ns=ended,
        terminal="fault" if fault else "pause",
        rx=rx,
        scl_low_ns=bounds(lows),
        scl_high_ns=bounds(highs),
        min_sda_setup_ns=min(setups),
        start_hold_ns=holds,
        restart_setup_ns=delimiters[:-1],
        stop_setup_ns=delimiters[-1],
        max_data_valid_ns=max(valid["data"]),
        max_ack_valid_ns=max(valid["ack"]),
        rise_intervals=len(intervals),
        min_rise_period_ns=min(intervals),
        short_periods=len(short),
        short_intervals_ns=short,
        period_counts_ns={str(t): n for t, n in sorted(Counter(periods).items())},
        clock_khz=[round(1_000_000 / t, 6) for t in sorted(set(periods))],
        peer_only_scl_low_ns=stretch,
    )


def load(folder):
    root = Path(folder)
    pins, loader = [(root / name).read_text() for name in ("pins.csv", "loader.csv")]
    if pins.startswith("ps,") and loader.startswith("ps,"):
        # The shared CSV parser expects a nanosecond label. Preserve the
        # exact integer ticks until converting both logs to decimal ns.
        rows, reports = parse("ns" + pins[2:], "ns" + loader[2:])
        return (
            [r._replace(ns=Decimal(r.ns) / 1000) for r in rows],
            [(Decimal(t) / 1000, op, bits) for t, op, bits in reports],
        )
    return parse(pins, loader)


def decode(folder, case):
    def numeric(value):
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, list):
            return [numeric(v) for v in value]
        return value

    return {key: numeric(value) for key, value in check(*load(folder), case).items()}


def controls(folder, case):
    """Tamper before hashing. Each control must fail the waveform/host grade."""
    rows, loader = load(folder)
    check(rows, loader, case)
    rejected = []

    def reject(label, changed, reports=loader):
        try:
            check(changed, reports, case)
        except ValueError:
            rejected.append(label)
        else:
            raise ValueError(f"{case}: accepted {label}")

    def move(index, ns):
        changed = rows.copy()
        changed[index] = changed[index]._replace(ns=ns)
        return changed

    rises = [i for i, r in enumerate(rows) if i and r.pads & SCL and not rows[i - 1].pads & SCL]
    falls = [i for i, r in enumerate(rows) if i and not r.pads & SCL and rows[i - 1].pads & SCL]
    i = rises[0]
    # A one-nanosecond violation of each minimum, with normal sampling preserved.
    reject("short_low", move(i, rows[falls[0]].ns + 1299))
    reject("short_high", move(falls[1], rows[i].ns + 599))
    fast = check(move(rises[1], rows[i].ns + 2499), loader, case)
    require(fast["short_intervals_ns"][:1] == [2499], "missed overspeed")
    rejected.append("overspeed")
    change = next(k for k in range(falls[0] + 1, i) if rows[k].pads & SDA)
    reject("late_sda", move(change, rows[falls[0]].ns + 901))
    # Corrupt the first bit without breaking wired AND. Keep the controller
    # driving low until the second address bit, which was low already.
    altered = rows.copy()
    for k in range(change, falls[1] + 1):
        r = rows[k]
        altered[k] = r._replace(oe=r.oe | SDA, pads=r.pads & ~SDA)
    reject("address_bit", altered)

    ack = rises[8]
    # Insert a short pulse *inside* the ninth high. In an ACKed frame it
    # never changes the resolved bus, but the sender must still let go.
    r = rows[ack]
    pulse = [
        r._replace(ns=r.ns + 100, oe=r.oe | SDA, pads=r.pads & ~SDA),
        r._replace(ns=r.ns + 200),
    ]
    reject("self_ack", rows[: ack + 1] + pulse + rows[ack + 1 :])
    # Remove the STOP and retain the original terminal status and loader log.
    reject("missing_stop", rows[: rises[-2] + 1] + rows[-2:])
    if case.startswith("nack_"):
        t, op, uo = loader[0]
        reject("nack_no_fault", rows, [(t, op, uo ^ 0x80)])
    else:
        reports = loader.copy()
        t, op, uo = reports[1]
        reports[1] = (t, op, uo ^ 2)
        reject("readback_bit", rows, reports)
    if case == "stretched":
        changed = [
            r._replace(drive=r.drive & ~SCL, host=r.host | SCL, pads=r.pads | (SCL & ~r.oe))
            for r in rows
        ]
        reject("absent_stretch", changed)
    return rejected
