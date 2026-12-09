# SPDX-License-Identifier: Apache-2.0
"""Analyze every modeled transition, then sample the resolved bus at 50 MHz."""

import csv
from . import grade, run
from .bench import base
from .pxx1 import judge


def read_ps(path):
    with path.open() as f:
        reader = csv.reader(f)
        base.require(
            next(reader) == ["ps", "host", "drive", "pads", "oe"], "picosecond trace header"
        )
        rows = [(int(t), *(int(v, 16) for v in fields)) for t, *fields in reader]
    base.require(rows[0][0] == 0 and all(b[0] > a[0] for a, b in zip(rows, rows[1:])), "time order")
    base.require(
        all(not (d & o) and not ((h ^ v) & ~o) and not (o & 240) for _, h, d, v, o in rows),
        "ownership",
    )
    return rows


def edges(rows, index, bit):
    return [
        (b[0], (b[index] >> bit) & 1)
        for a, b in zip(rows, rows[1:])
        if (b[index] ^ a[index]) & (1 << bit)
    ]


def measure(rows, functional):
    # Each wire must make every transition in order. Track enable transitions too.
    delay = []
    transitions = {}
    for index in (3, 4):
        for bit in range(4):
            ideal = edges(functional, index, bit)
            actual = edges(rows, index, bit)
            base.require([v for t, v in actual] == [v for t, v in ideal], "changed individual wire")
            for (t, _), (tps, _) in zip(ideal, actual):
                delay.append(tps - 1000 * t)
                transitions.setdefault(t, []).append(tps)
    # 1 ps sampling offset occurs after each event in the public fixture.
    skew = max(max(g) - min(g) for g in transitions.values())
    base.require(min(delay) > 0 and max(delay) < 20000, "edge displaced by a full clock")
    return dict(edges=len(delay), delay_ps=[min(delay) - 1, max(delay) - 1], max_skew_ps=skew)


def samples(rows, period_ps=20000):
    # Sample at t = 0, 20, 40, ... ns. Keep the last value visible at each tick.
    sampled = {}
    end = rows[-1][0] // period_ps
    for t, h, d, v, o in rows:
        tick = (t + period_ps - 1) // period_ps
        if tick <= end:
            sampled[tick] = (h, d, v, o)
    sampled[end] = rows[-1][1:]
    return [(k * period_ps // 1000, *value) for k, value in sampled.items()]


def analyze(role, rows, key, ann=None):
    if role == "pxx1":
        timed = [(t / 1000, h, d, v, o) for t, h, d, v, o in rows]
        return {"frame": judge.check(timed, judge.cases()["upper"])["frames"][0]}, None
    fw, values, words = run.parameters(role, key)
    from .external.runner import read_csv

    ref = read_csv(base.ROOT / "results/build7/census/tasks" / role / "0/rtl/pins.csv")
    metrics = measure(rows, ref)
    observed = samples(rows)
    if ann is None:
        ann = run.outside(role, observed, fw)
    base.require(
        grade.check(role, ann, values[0], observed)
        and not grade.check(role, ann, values[1], observed),
        "timed decode " + role,
    )
    return dict(payload=values[0], annotations=len(ann), sample_period_ns=20, **metrics), ann
