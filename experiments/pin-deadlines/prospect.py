# SPDX-License-Identifier: Apache-2.0
"""Prepare a fixed matched phase grid and gate predictions using firmware and static data only."""

from deadline import views, ranked, sample, case
from fresh.targets import exchanges
from bisect import bisect_right
import json

ROLES = ["jtag", "microwire"]
BUDGET = {"jtag": 90000, "microwire": 110000}


def trial(kind, engine, grid):
    events, checks, bits = [], [], []
    start = 2000000
    for group in range(6):
        for byte in (0x55, 0xAA):
            x = getattr(exchanges, kind)(byte)
            launches = [a for a, b, v in x["bits"]]
            shifts = [0] + [
                (p - (start + a) + 10000) % 20000 - 10000
                for p, a in zip(grid[group * 7 : group * 7 + 7], launches[1:])
            ]

            def absolute(t):
                j = bisect_right(launches, t) - 1
                return start + t + (shifts[j] if j >= 0 and t <= x["bits"][j][1] else 0)

            events.extend((absolute(t), v << 2) for t, v in x["events"])
            checks.extend((absolute(t), oe, val) for t, oe, val in x["checks"])
            for i, (launch, read, val) in enumerate(x["bits"]):
                assert read - launch == ({"jtag": 1000000, "microwire": 500000}[kind])
                if not i:
                    continue
                assert val != x["bits"][i - 1][2]
                a, b = absolute(launch), absolute(read)
                assert a % 20000 == grid[group * 7 + i - 1] and b - a == read - launch
                bits.append(
                    dict(
                        launch=a,
                        read=b,
                        direction="rise" if val else "fall",
                        byte=byte,
                        index=i + 1,
                        phase=a % 20000,
                    )
                )
            start += x["duration_ps"] + 3000000
    assert all(s < t for (s, _), (t, _) in zip(events, events[1:]))
    transitions = {t: v & 4 for t, v in events}
    for b in bits:
        assert transitions[b["launch"]] == (0 if kind == "jtag" else 4)
    assert len(bits) == 84 and len(set((b["phase"], b["direction"]) for b in bits)) == 84
    header = f"{ROLES.index(kind)} {engine} {len(events)} {start}\n"
    schedule = header + "".join(f"{t} {v:x}\n" for t, v in events)
    return dict(kind=kind, engine=engine, checks=checks, bits=bits, duration=start), schedule


def predict():
    result = {}
    for view in views():
        setups = []
        schedule = ""
        for kind in ROLES:
            step = case(kind)
            order = ranked(step, 2, 3, BUDGET[kind])
            rows = [
                next(v for v in group if v["corner"] == view) for group in (order[0], order[-1])
            ]
            assert [r["engine"] for r in rows] == [0, 3]
            grid = [500 + 1000 * i for i in range(20)]
            for row in rows:
                grid.extend(
                    (row["boundary_ps"] + d) % 20000
                    for d in (-105, -55, -25, -15, -5, 5, 15, 25, 55, 105, 205)
                )
            assert len(set(grid)) == 42 and all(row["boundary_ps"] not in grid for row in rows)
            grid = sorted(grid)
            for row in rows:
                spec, sequence = trial(kind, row["engine"], grid)
                schedule += sequence
                for b in spec["bits"]:
                    b["prediction"] = sample(row, b["phase"], b["direction"])
                forecast = [b["prediction"] for b in spec["bits"]]
                spec.update(
                    screen=row,
                    step=step,
                    stress=BUDGET[kind] - 1000,
                    grid_peak=max(forecast),
                    late=sum(x > BUDGET[kind] - 1000 for x in forecast),
                )
                setups.append(spec)
        result[view] = (setups, schedule)
    return result


def render():
    for name, (setups, schedule) in predict().items():
        yield name + ".json", json.dumps(setups, indent=1) + "\n"
        yield name + ".txt", schedule
