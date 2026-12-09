# SPDX-License-Identifier: Apache-2.0
"""Extra cross-check from the first input wait through the last visible edge."""

from collections import Counter
import re

from runpy import run_path
from .bench import base, RELEASE, stimulus, response


Engine = run_path(str(base.ROOT / "test/build7_reference/model.py"))["Engine"]


def slot0(log, end):
    finish = int(re.search(r"finish called at\s+(\d+) \(1ps\)", log)[1])
    origin = (finish - 2) // 1000 - (end + RELEASE)
    # Twelve clocks in reset, two more qualifying release, then the owner advances.
    base.require(origin > 0 and origin % 20 == 0, "capture phase")
    return (origin // 20 - 14) % 4


def trace(words, x, end, phase):
    # At capture start COUNT already ran. Clock is high at the idle peer,
    # so WAIT for a low clock cannot yet have completed.
    engine = Engine(dict(enumerate(words)), pc=1, count=8)
    queue = iter(stimulus(x, end)[1:])
    event = next(queue)
    meta = synced = host = pads = 255
    rows = [(0, 255, 0, 255, 0)]
    counts, ram = Counter(), [0] * 512
    tick = 0
    while tick * 20 + 10 < end + RELEASE:
        t = tick * 20 + 10
        if t >= event[0]:
            host = event[1]
            pads = host
            event = next(queue)
        before = pads
        engine.step(synced, (tick + phase) % 4 == 0, ram, counts)
        base.require(
            engine.running and not engine.watchdog, "unexpected stop or watchdog"
        )
        synced, meta = meta, before
        oe = engine.oe
        pads = (engine.pins & oe) | (host & ~oe)
        if t < RELEASE:
            base.require(not oe, "early model output")
        elif (pads, oe) != rows[-1][3:]:
            rows.append((t - RELEASE, 255, 0, pads, oe))
        if engine.pc == len(words) - 1 and not engine.pending:
            break
        tick += 1
        if t > RELEASE and engine.delay >= 2:
            # No reads or writes in a delay. The peer has released the bus.
            meta = synced = pads
            tick += engine.delay
            engine.delay = 0
    base.require(rows[-1][0] < end, "end edge")
    rows.append((end, 255, 0, pads, engine.oe))
    return rows


def match(path, words, x, end):
    observed = response(base.capture(path / "pins.csv", stimulus(x, end)))
    phase = slot0((path / "simulation.log").read_text(), end)
    predicted = trace(words, x, end, phase)
    base.require(predicted == observed, f"model mismatch {path}")
    return phase
