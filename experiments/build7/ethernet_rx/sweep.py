# SPDX-License-Identifier: Apache-2.0
"""Phase, frequency and per-transition jitter sweep of the 133-word sampler."""

from collections import Counter
import csv
from dataclasses import astuple
from pathlib import Path

import sys
from experiments.build7.blind.run import ROOT

sys.path.insert(0, str(ROOT / "test" / "build7_reference"))
from model import Engine
from receiver import sampler
from stimulus import Trial, frame, signal

PROGRAM = dict(enumerate(sampler()))
PHASES = [500 + 1000 * i for i in range(20)]
JITTERS = [0, 1000, 2000, 3000, 4000, 5000, 6000, 8000, 10_000]
RATES = [-1000, -100, 0, 100, 1000]


def test(t):
    edges = signal(t)
    stream = iter(edges)
    at, val = next(stream)
    e = Engine(PROGRAM)
    count = Counter()
    bits = []
    line = 0
    coincident = 0
    # The bench samples on rising edges 10 ns from the origin, then every
    # 20 ns. Exact coincidences use the old level in this digital model.
    # The two input flops add a uniform two-clock translation.
    for clk in range(-190_000, 58_500_000, 20_000):
        now = clk - t.phase
        if now == at:
            coincident += 1
        while now > at:
            line = val
            at, val = next(stream, (10**12, 0))
        e.step(line, False, None, count)
        assert not e.fault
        if e.pins & 2:
            bits.append((e.pins >> 2) & 1)
    expected = [(b >> i) & 1 for b in frame(t) for i in range(8)]
    mismatch = next((i for i, (a, b) in enumerate(zip(bits, expected)) if a != b), None)
    if mismatch is None and len(bits) != len(expected):
        mismatch = min(len(bits), len(expected))
    return mismatch, len(bits), coincident


def main():
    with Path("sweep.csv").open("w") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "seed",
                "phase_ps",
                "ppm",
                "jitter_ps",
                "damage",
                "first_wrong_bit",
                "strobes",
                "coincident_edges",
            ]
        )
        for jitter in JITTERS:
            for rate in RATES:
                cases = [
                    Trial(seed, phase, rate, jitter) for seed in (101, 505) for phase in PHASES
                ]
                results = [test(t) for t in cases]
                for t, result in zip(cases, results):
                    w.writerow([*astuple(t), *result])
                print(jitter, rate, sum(r[0] is None for r in results), "/", len(cases), flush=True)


if __name__ == "__main__":
    main()
