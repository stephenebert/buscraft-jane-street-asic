"""Mode 0 receive experiment at its registered 20x accelerated wire rate."""
from bisect import bisect_right
from . import catalog_peer as peer
from .report_case import make_report, check_report, prefix, wrong_report as wrong
from .report_session import Frame
from .report_wire import require, check_parts

T = 1111  # 50 MHz clocks in one accelerated half-symbol


def frame(x, bad):
    p = peer.catalog_wave("ir_rc6", x)
    start = next(t for t, h, _ in p if not h & 1)
    data = start + 8 * T
    if bad:
        p = prefix(p, data, 255, 1)
    anchor = data + 44 * T
    return Frame(p, anchor, anchor, x)


def make(values, phase):
    return make_report("ir_rc6", frame, values, phase)


def decode_wire(points, x, bad):
    times, levels = zip(*points)
    require(levels[0] == 1, "RC6 idle")
    lead = times[1]
    require(times[2] - lead == 6 * T * 20, "RC6 start low")
    if bad:
        require(len(times) == 3 and levels[-1] == 1, "extra data following truncated RC6 leader")
        return {"leader_only": True}
    pos = lead + 8 * T * 20
    decoded = []
    for i in range(21):
        half = (2 if i == 4 else 1) * T * 20
        left, right = [levels[bisect_right(times, pos + offset) - 1]
                       for offset in (half // 2, half + half // 2)]
        require(left != right, "missing RC6 mid-bit transition")
        decoded.append(right)
        pos += 2 * half
    field = int("".join(map(str, decoded)), 2)
    require(field == (1 << 20) | (0x12 << 8) | x, "RC6 start, mode, toggle, address or data")
    require(levels[bisect_right(times, pos + T * 20) - 1] == 1, "RC6 idle after frame")
    return {"mode": 0, "toggle": 0, "address": 0x12, "command": x}


def check(rows, meta):
    authorless = check_parts(rows, meta, decode_wire)
    return dict(check_report(rows, meta), wire_fields=authorless)
