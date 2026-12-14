# SPDX-License-Identifier: Apache-2.0
"""Plot host samples from the saved firmware experiment, after verifying the prediction."""

from pathlib import Path
from zipfile import ZipFile
from tempfile import TemporaryDirectory
from bisect import bisect_right
import sys
import json
import matplotlib as mpl
import matplotlib.pyplot as plt

import challenge as test

here = Path(__file__).resolve().parent
if len(sys.argv) != 2:
    raise SystemExit("usage: plot.py output.png")
meta = json.loads((here / "forecast.json").read_bytes())
with TemporaryDirectory() as d:
    root = Path(d)
    test.prepare_both(root, meta["seed"])
    curves, forecast = test.predictions(root, meta["seed"])
    assert forecast == meta
with ZipFile(here / "challenge.zip") as z:
    traces = [z.read(n + ".txt") for n in test.NAMES]
test.evaluate(lambda k: traces[test.NAMES.index(k)], curves, meta)
samples = curves[0][2][-1][-16:]
origin = samples[0] - 1250000
finish = samples[-1] + 1250000
first = meta["first_difference_ps"]


def x(t):
    return (t - origin) / 2500000


def read(rows, col):
    lines = {}
    for r in rows.splitlines():
        t, v = r.split()
        lines[int(t)] = int(v[col : col + 1])
    changes = [(t, v) for t, v in lines.items() if t <= finish]
    changes = [v for i, v in enumerate(changes) if i == 0 or v[1] != changes[i - 1][1]]
    a = bisect_right(changes, (origin, 2))
    return [(origin, changes[a - 1][1])] + changes[a:] + [(finish, changes[-1][1])]


signals = [read(traces[0], 1), read(traces[0], 3), read(traces[1], 3)]
assert signals[0] == read(traces[1], 1)


def at(line, t):
    return line[bisect_right(line, (t, 2)) - 1][1]


assert (
    next(
        t
        for t in sorted({v[0] for line in signals for v in line})
        if at(signals[1], t) != at(signals[2], t)
    )
    == first
)
mpl.rcParams["font.family"] = "DejaVu Sans"
ink = "#142535"
mid = "#536672"
pine = "#00746B"
rust = "#AC4012"
fig = plt.figure(figsize=(13, 5.45), dpi=156, facecolor="#FFFFFF")
ax = fig.add_axes([0.185, 0.235, 0.771, 0.51])
ax.set(xlim=(-0.03, 16.03), ylim=(-0.16, 3.54))
ax.axis("off")
ax.axvspan(1, 2, facecolor="#FCEAD2")
for i in range(17):
    ax.axvline(i, color=("#bac7ca" if i % 4 == 0 else "#e3e9ea"), lw=0.9, zorder=0)
for i, t in enumerate(samples):
    ax.text(
        x(t),
        3.33,
        str(i + 1),
        ha="center",
        va="center",
        fontsize=10.5,
        color=(rust if i == 1 else mid),
        weight=("bold" if i == 1 else "normal"),
    )
for j, (line, label, comment, color) in enumerate(
    zip(
        signals,
        ["SPI clock", "Original", "Changed"],
        ["400 kHz", "CRC   F834", "CRC   94A0"],
        [mid, pine, rust],
    )
):
    low = 2.44 - j * 1.15
    h = 0.52
    ax.step(
        [x(t) for t, v in line],
        [low + h * v for t, v in line],
        where="post",
        color=color,
        lw=1.8 if j else 1.2,
        solid_capstyle="butt",
        zorder=3,
    )
    ax.text(
        -2.85,
        low + 0.36,
        label,
        va="center",
        ha="left",
        color=color,
        weight="bold",
        size=12.5,
    )
    ax.text(-2.85, low + 0.064, comment, va="center", ha="left", color=mid, size=10.5)
    if not j:
        continue
    for i, t in enumerate(samples):
        v = at(line, t)
        ax.plot(
            x(t),
            low + h * v,
            "o",
            ms=5.2,
            markeredgewidth=1,
            markeredgecolor="white",
            color=color,
            zorder=5,
        )
        ax.text(
            x(t),
            low + h * 0.5,
            str(v),
            ha="center",
            va="center",
            color=ink,
            weight="bold",
            size=11,
        )
ax.plot(
    [x(first), x(first)], [0.79, 1.69], lw=1.0, color=rust, linestyle="--", zorder=1
)
fig.text(
    0.048,
    0.901,
    "The first wrong bit came after all 512 bytes",
    fontsize=22,
    weight="bold",
    color=ink,
)
fig.text(
    0.048,
    0.825,
    "One instruction changed from 4421 to 4420. The data stayed the same. These are the last 16 bits of the read.",
    fontsize=12.2,
    color=mid,
)
fig.text(0.048, 0.697, "CRC bit", fontsize=10.5, color=mid)
fig.text(0.048, 0.134, "Bit 2", fontsize=12.2, color=rust, weight="bold")
fig.text(
    0.100,
    0.134,
    "The model predicted the falling edge at 21.410120 ms. The RTL trace put it there, 1.130 µs before the host sampled.",
    fontsize=11.2,
    color=ink,
)
fig.text(
    0.048,
    0.065,
    "Buscraft   /   CMD17, sector 7       •       Dots mark host samples on rising clock edges. Times are relative to capture start and rounded to 1 ns.",
    fontsize=9.6,
    color=mid,
)
fig.savefig(sys.argv[1])
