"""Observe pad 0 independently of its driver; top-level scorer checks ownership."""
from bisect import bisect_right
from .report_session import section


def wire(rows):
    points = []
    for row in rows:
        level = row[3] & 1
        if not points or level != points[-1][1]:
            points.append((row[0], level))
    return points


def pulses(points, active):
    return [(ta, tb - ta) for (ta, v), (tb, _) in zip(points, points[1:]) if v == active]


def check_parts(rows, meta, decode):
    fields = []
    for case in meta["cases"]:
        part = section(rows, case["start_ns"], case["end_ns"])
        points = wire(part)
        fields.append(decode(points, case["raw"], case["negative"]))
    return fields


def require(condition, message):
    if not condition:
        raise ValueError(message)
