# SPDX-License-Identifier: Apache-2.0
"""Grade saved pin histories independently of the HDL peer."""

from bisect import bisect_right
import csv
from dataclasses import dataclass
from io import StringIO
from zipfile import Path as ZipPath, ZipFile

from experiments.build7.can_arbitration.check import BIT, decode, require
from experiments.build7.can_transceiver.check import DELAY, read


@dataclass(frozen=True)
class Case:
    name: str
    period: int = BIT
    lag: int = 3000
    bad: bool = False
    flip_stuff: int = -1


def cases():
    yield Case("aligned", lag=0)
    offsets = (1000, 2000, 2500, 5000, 7500, 10000, 12500, 15000)
    for ppm in sorted([0, *offsets, *(-p for p in offsets)]):
        yield Case(f"period{ppm:+d}", period=BIT + 8 * ppm)
    for ns in (503, 1003, 2003, 3003, 3503):
        yield Case(f"lag{ns}", lag=1000 * ns)
    yield Case("bad_crc", bad=True)
    for pos in (17, 35, 42):
        yield Case(f"bad_stuff_{pos}", flip_stuff=pos)


def inspect(case, rows, pulses):
    times, starts, expected, observed = [], [], [], []
    edges = {k: [] for k in (1, 2, 3)}  # request_n, peer, TXD
    bus = rx = 1
    idle = 0
    for i, row in enumerate(rows):
        t, req, peer, txd, level, oe = row
        require(oe == 0x7E and {req, peer, txd, level} <= {0, 1}, "pin levels or directions")
        require(not times or t >= times[-1], "edge order")
        times.append(t)
        for k in edges:
            if i and rows[i - 1][k] != row[k]:
                edges[k].append(t)
        if peer & txd != bus:
            bus = peer & txd
            expected.append((t + DELAY, bus))
        if level != rx:
            observed.append((t, level))
            rx = level
            if rx:
                idle = t
            elif t - idle >= 10 * BIT:
                starts.append(t - DELAY)

    require(rows[0] == (0, 1, 1, 1, 1, 0x7E) and all(rows[-1][1:]), "idle endpoints")
    require(observed == expected, "RXD feedback")
    require(len(starts) in (3, 4), "seed, race, retry, optional fresh send")
    require(edges[1][1::2] == starts[1::2] and len(edges[1]) % 2 == 0, "send requests")
    for request, start in zip(edges[1][::2], starts[1::2]):
        require(0 < start - request < BIT // 8, "request timing")

    def at(t):
        return rows[bisect_right(times, t) - 1]

    retry = retry_crc = residue = fresh = None
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else times[-1]
        epoch, period = (start + case.lag, case.period) if i == 1 else (start, BIT)
        owner = 2 if i < 2 else 3
        samples = [at(epoch + period * j + period // 2) for j in range(54)]
        raw = [row[owner] for row in samples]
        # For the stuff-error controls, verify the violation at the pins
        # before repairing that one bit in a copy to identify the frame.
        malformed = i == 1 and case.flip_stuff >= 0
        decoded = raw.copy()
        if malformed:
            pos = case.flip_stuff
            require(raw[pos - 5 : pos + 1] == [raw[pos]] * 6, "missing stuff error")
            decoded[pos] ^= 1
        n, ident, value, crc, rem, stuff = decode(decoded)
        if malformed:
            require(pos in stuff, "injected error outside stuff bit")
        require([row[4] for row in samples[:n]] == raw[:n], "wire vs transmitter")
        require(end - epoch >= (n + 13) * period, "short trailer")
        slot = epoch + (n + 1) * period

        # Check every change of *both* drives, including masked low pulses.
        def changes(k):
            return [t for t in edges[k] if start <= t < end]

        levels = [1] + raw[:n] + [1]
        body = [epoch + j * period for j in range(n + 1) if levels[j] != levels[j + 1]]
        require(changes(owner) == body, "unexpected transmitter drive")
        other = changes(5 - owner)
        if i == 0:
            require((ident, value, rem) == (0x223, 0x92, 0), "seed")
            require(
                len(other) == 2
                and slot <= other[0] < slot + period // 2 < other[1] <= slot + period,
                "seed ACK",
            )
        elif i == 1:
            require((ident, value, rem) == (0x155, 0x96, int(case.bad)), "peer frame")
            require(
                other[:2] == [start, start + BIT] and samples[1][2:4] == (0, 1),
                "loss at first identifier bit",
            )
            ack = other[2:]
            require(
                not ack or (len(ack) == 2 and slot - period < ack[0] < ack[1] < slot + 2 * period),
                "unexpected drive after loss",
            )
            contained = bool(ack and slot <= ack[0] < ack[1] <= slot + period)
            midpoint = samples[n + 1][3] == 0  # peer is recessive here
            offsets = [(x - slot) // 1000 for x in ack] if ack else ["", ""]
            bits = [v for j, v in enumerate(raw[:n]) if j not in stuff]
        else:
            require(ident == 0x555, "local ID")
            if i == 2:
                retry, retry_crc, residue = value, crc, rem
                require((len(starts) == 4) == (value == 0x37 and rem == 0), "retry handling")
            else:
                require(rem == 0 and value in (0x33, 0x37), "fresh reply")
                fresh = f"{value:02X}"
            require(other == ([] if rem else [slot, slot + period]), "peer ACK ownership")

    # Engine 0 issues short data strobes and a long strobe to flush on abort.
    require(
        all(w in (2_420_000, 19_540_000) and v in (0, 1) for _, w, v in pulses),
        "strobe width or data",
    )
    flush = pulses[-1][1] == 19_540_000
    data = pulses[:-1] if flush else pulses
    require(all(w == 2_420_000 for _, w, _ in data), "unexpected flush")
    matches = [v for t, w, v in data] == bits
    if case.bad:
        require(matches and not ack and fresh == "37", "corrupt CRC control")
    elif case.flip_stuff >= 0:
        require(flush and not ack and residue != 0 and fresh is None, "stuff error control")
        require([v for _, _, v in data] == bits[: len(data)], "wrong prefix before abort")
    elif abs(case.period - BIT) <= 80_000:
        require(matches and not flush and ack and fresh == "33", "data or reply")
    # For aborts in the CRC sequence, compare the entire observed retry
    # tail against the aligned tail shifted by the missing strobe count.
    tail = (retry << 15) | retry_crc
    if case.name == "aligned":
        require(tail == (0x37 << 15) | 0x1ED7, "aligned payload and CRC")
    if flush and len(data) >= 27:
        require(tail == ((0x37 << 15) | 0x1ED7) >> (42 - len(data)), "shifted retry tail")
    strobes = [t - starts[1] for t, _, _ in data]
    return (
        strobes,
        matches,
        [
            case.name,
            case.period // 1000,
            case.lag // 1000,
            len(data),
            int(matches),
            int(flush),
            *offsets,
            int(contained),
            int(midpoint),
            f"{retry:02X}",
            f"{retry_crc:04X}",
            f"{residue:04X}",
            fresh,
        ],
    )


def validate(path):
    out = StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        "case period_ns lag_ns bits bits_match abort ack_on_ns ack_off_ns contained midpoint retry retry_crc crc_remainder fresh".split()
    )
    with ZipFile(path) as z:
        paths = ZipPath(z)
        for case in cases():
            root = paths / case.name
            with (root / "samples.csv").open() as f:
                data = csv.reader(f)
                require(next(data) == ["rise_ps", "width_ps", "bit"], "strobe columns")
                pulses = [tuple(map(int, row)) for row in data]
            strobes, matches, result = inspect(case, read(root / "events.csv"), pulses)
            if case.name == "aligned":
                reference = strobes
            if matches:
                require(strobes == reference, "strobe timing changed")
            writer.writerow(result)
    return out.getvalue()


GATE_CASES = ("aligned", "period+12500", "bad_stuff_42")


def compare_gates(rtl_path, gates_path):
    """Check the recorded discrepancy explicitly, retaining both actual captures."""
    with ZipFile(rtl_path) as rtl, ZipFile(gates_path) as gates:
        require(len(gates.namelist()) == 2 * len(GATE_CASES), "gate capture count")
        for name in GATE_CASES:
            events = f"{name}/events.csv"
            require(rtl.read(events) == gates.read(events), f"{name} bus logs differ")

            def pulses(z):
                rows = csv.reader(z.read(f"{name}/samples.csv").decode().splitlines())
                require(next(rows) == ["rise_ps", "width_ps", "bit"], "gate columns")
                return [tuple(map(int, row)) for row in rows]

            expected = [(rise - 20_000, width, bit) for rise, width, bit in pulses(rtl)]
            require(pulses(gates) == expected, f"{name} strobe timing, width or data")
