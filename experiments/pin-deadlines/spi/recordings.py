# SPDX-License-Identifier: Apache-2.0
"""Decode archived host observations independently of instruction execution."""
from itertools import product
from model import TICK, LEAD, WIRE, Outputs, grade
from sources import require

PHASES = (0, 6250, 12500, 18750)
BYTES = (0, 127, 255, 165)
REFERENCE = 195_000


def decode(raw, name, half):
    """Return remote MISO transitions relative to the clock before frame launch."""
    result = {}
    for block in raw.decode().split("B ")[1:]:
        head, *events, end = block.splitlines()
        idx, period, phase, byte, *tail = map(int, head.split())
        if period != half:
            continue
        require(tail == ([] if name == "base" else [0]), "unexpected fixture")
        edges, request, changes = [], [], []
        prev = None
        for row in events:
            tag, trial, time, cs, clk, mosi, miso, oe = row.split()
            t = int(time)
            require(tag == "E" and int(trial) == idx and oe in ("00", "02"), "event")
            if prev is None:
                start = t
                origin = t - phase - 1
                require(cs == "1" and clk == "0" and miso == "z" and
                        origin % TICK == TICK // 2, "phase or idle")
            else:
                require(t >= prev, "event order")
                if clk != old_clk:
                    require(cs == "0", "clock outside select")
                    edges.append(t - start)
                    if clk == "1":
                        require(oe == "02" and miso in ("0", "1"), "undriven")
                        request.append(mosi)
                if miso != old_miso:
                    changes.append((t-origin, miso))
            prev, old_clk, old_miso = t, clk, miso
        require(edges == [LEAD+i*half for i in range(32)], "host clock")
        require(int("".join(request[:8]), 2) == byte, "request")
        tag, trial, time, oe, status = end.split()
        require(tag == "Z" and int(trial) == idx and oe == "00" and old_miso == "z" and
                status == ("21" if name == "base" else "20"), "release or status")
        require((phase, byte) not in result, "duplicate trial")
        grade(changes, phase, byte, half)
        result[phase, byte] = changes
    require(set(result) == set(product(PHASES, BYTES)), "incomplete recording")
    return result


def calibrate(raw):
    """Only use original 195 ns transitions. Assume output arrival in [wire, tick)."""
    seen = {key: set() for key in Outputs._fields}
    for changes in decode(raw, "base", REFERENCE).values():
        for i, (t, bit) in enumerate(changes):
            key = "enable" if i == 0 else {"0": "fall", "1": "rise", "z": "release"}[bit]
            seen[key].add(t % TICK)
    require(all(len(s) == 1 and min(s) >= WIRE for s in seen.values()), "inconsistent latency")
    return Outputs(*(next(iter(s)) for s in seen.values()))
