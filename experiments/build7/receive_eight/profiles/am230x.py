"""Receive and validate a composite host/sensor transaction at accelerated timing."""
from . import catalog_peer as peer
from .report_case import make_report, check_report, prefix, wrong_report as wrong
from .report_session import Frame
from .report_wire import pulses, require, check_parts


def frame(x, bad):
    p = peer.catalog_wave("am230x", x)
    start = next(t for t, h, _ in p if not h & 1)
    # Valid checksum high ends on the falling edge starting the trailing 625-cycle low.
    anchor = p[-3][0]
    if bad:
        p = prefix(p, start + 15000, 255, 1)
    return Frame(p, anchor, anchor, x)


def make(values, phase):
    return make_report("am230x", frame, values, phase)


def decode_wire(points, x, bad):
    lows = pulses(points, 0)
    require(points[0][1] == 1 and lows[0][1] == 15000 * 20, "missing AM230x host start")
    if bad:
        require(len(lows) == 1 and points[-1][1] == 1, "unexpected AM230x sensor response")
        return {"host_only": True}
    require(len(lows) == 43 and lows[1][1] == 1000 * 20, "sensor header or data-bit count")
    require(lows[1][0] - sum(lows[0]) == 375 * 20, "host release duration")
    require(lows[2][0] - sum(lows[1]) == 1000 * 20, "sensor response high")
    require(all(length == 625 * 20 for _, length in lows[2:]), "data/trailer low")
    limits = {350 * 20: 0, 875 * 20: 1}
    bits = []
    for here, next_low in zip(lows[2:-1], lows[3:]):
        high = next_low[0] - sum(here)
        require(high in limits, "invalid AM230x data high")
        bits.append(limits[high])
    data = [int("".join(map(str, bits[i:i+8])), 2) for i in range(0, 40, 8)]
    require(data[:4] == [1, x, 0, 225] and data[4] == sum(data[:4]) % 256, "payload/checksum")
    return {"bytes": data, "checksum_ok": True}


def check(rows, meta):
    observed = check_parts(rows, meta, decode_wire)
    return dict(check_report(rows, meta), wire_fields=observed)
