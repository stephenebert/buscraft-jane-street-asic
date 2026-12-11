"""Accelerated calendar receiver. Append a real minute marker pulse to close the minute."""
from . import catalog_peer as peer
from .report_case import make_report, check_report, wrong_report as wrong
from .report_session import Frame
from .report_wire import pulses, require, check_parts


def frame(x, bad):
    original = peer.catalog_wave("dcf77", x)
    p = original[:-1]
    highs = [i for i, (_, h, _) in enumerate(p) if h & 1]
    require(len(highs) == 60, "expected one sync pulse and 59 data pulses")
    if bad:
        i = highs[29]  # prior second 58, then data 0..28; bit 28 is P1
        rise, fall = p[i][0], p[i+1][0]
        width = fall - rise
        require(width in (50, 100), "unrecognized parity width")
        p[i+1] = (rise + 150 - width, *p[i+1][1:])
    closing = p[highs[1]][0] + 60 * 500
    p.extend([(closing, 255, 1), (closing+50, 254, 1), original[-1]])
    return Frame(p, closing, closing, x % 60)


def make(values, phase):
    return make_report("dcf77", frame, values, phase)


def decode_wire(points, x, bad):
    high = pulses(points, 1)
    require(points[0][1] == 0 and len(high) == 61, "DCF77 pulse count/idle")
    require(high[0][1] == high[-1][1] == 1000, "boundary pulse duration")
    intervals = [b[0] - a[0] for a, b in zip(high, high[1:])]
    require(intervals == [20000] + [10000]*58 + [20000], "minute markers / pulse schedule")
    widths = {1000: 0, 2000: 1}
    require(all(w in widths for _, w in high), "invalid DCF77 pulse width")
    b = [widths[w] for _, w in high[1:-1]]
    require(b[:21] == [0]*18 + [1,0,1], "fixed control/timezone")
    def unpack(bits):
        weights = [1, 2, 4, 8, 10, 20, 40, 80]
        return sum(weight * bit for weight, bit in zip(weights,bits))
    fields = [unpack(b[i:j]) for i,j in ((21,28),(29,35),(36,42),(42,45),(45,50),(50,58))]
    require(fields == [x % 60, 14, 6, 7, 12, 26], "minute/hour/date data")
    parity = [sum(b[i:j]) % 2 == 0 for i,j in ((21,29),(29,36),(36,59))]
    require(parity == [not bad, True, True], "wrong calendar parity")
    return {"fields": fields, "even_parity_ok": parity, "closing_marker": True}


def check(rows, meta):
    observed = check_parts(rows, meta, decode_wire)
    return dict(check_report(rows, meta), wire_fields=observed)
