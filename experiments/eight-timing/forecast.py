# SPDX-License-Identifier: Apache-2.0
"""Predict every change of OE and data on the four mapped pads before the draw."""

from collections import Counter
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import argparse
import json
import lzma
import runpy
import sys
import tempfile
from gen import inputs

HERE = Path(__file__).resolve().parent
TRIAL = "538e86d8076953efbfbc3d8b3f10745e677612b7"
BASE = "1ef3bd6e1813dc480e55bf086b23b0c89f444260"
ENGINES = dict(
    onewire_link=0, dcf77=3, swd=0, dali=0, ir_rc6=3, microwire=0, t55xx=0, am230x=3
)
CORNERS = ("fast", "typ", "slow")
T = 20000
N = 64


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(p):
    return sha256(Path(p).read_bytes()).hexdigest()


def seed(role, index):
    return sha256(f"eight-timing/v1/{role}/{index}".encode("ascii")).hexdigest()


def host(path):
    return [
        (int(c), int(h, 16), int(d, 16))
        for c, h, d in (line.split() for line in Path(path).read_text().splitlines())
    ]


def owner(n, engine):
    # Read revision (8 frames), 3 commands, route (31), each word written
    # and checked, 3 extra frames for upper page addresses, START (3).
    frames = 8 + 9 + 31 + 17 * n + 3 * max(0, n - 256) + 3
    frames += 31 * (engine != 0) + (engine >= 2)
    # Five cycles/frame, twelve after reset release (first two still in
    # qualified reset), then 32 ticks after START.
    return (10 + frames * 5 + 32) % 4


def execute(Engine, words, points, eng, offset=1, first=None):
    """Reference interpreter at 50 MHz. No simulated gate results as inputs."""
    if first is None:
        first = owner(len(words), eng)
    cpu = Engine(dict(enumerate(words)))
    ram, counts = [0] * 512, Counter()
    meta = sync = points[0][1] & 15
    edges = []
    tick = -32
    for index, (c, h, _) in enumerate(points[:-1]):
        stop = points[index + 1][0] + offset
        while tick < stop:
            if tick == 0:
                initial = [cpu.oe, cpu.pins]
            pc = cpu.pc
            used = sync
            issued = not cpu.delay and cpu.pending is None
            prev = cpu.oe, cpu.pins
            raw = ((h & ~cpu.oe) | (cpu.pins & cpu.oe)) & 15
            cpu.step(sync, (first + tick) % 4 == eng, ram, counts)
            sync, meta = meta, raw
            tick += 1
            if prev != (cpu.oe, cpu.pins) and tick > 0:
                for k, x in enumerate((cpu.oe, cpu.pins)):
                    for pin in range(4):
                        if (prev[k] ^ x) & (1 << pin):
                            edges.append([tick - 1, pc, k, pin, (x >> pin) & 1])
            # An uninterrupted WAIT, blocked WAIT_PIN or armed EDGE_SHIFT
            # cannot produce an event before the next input change.
            if tick <= 0 or cpu.watchdog:
                continue
            if cpu.delay:
                skip = min(stop - tick, cpu.delay)
                if skip:
                    stable = ((h & ~cpu.oe) | (cpu.pins & cpu.oe)) & 15
                    sync, meta = (stable if skip > 1 else meta), stable
                    tick += skip
                    cpu.delay -= skip
            elif (
                issued
                and used == sync == meta == raw
                and pc == cpu.pc
                and words[pc] >> 12 == 8
                and prev == (cpu.oe, cpu.pins)
            ):
                tick = stop
    check(cpu.running and not cpu.fault and edges, "no valid predicted run")
    return initial, edges


def coefficients(repo, eng, edges):
    sys.path.insert(0, str(repo / "experiments/pin-deadlines"))
    import deadline

    out = {}
    for corner in CORNERS:
        v = deadline.views()[corner]
        check(min(v["global_slack"].values()) >= 0, "global timing")
        table = {}
        for k, i, b in sorted(set(tuple(x[2:]) for x in edges)):
            arc = v[("oe", "outputs")[k]][eng][i][i][("fall", "rise")[b]]
            check(min(arc["min"], arc["max"]) >= 0, "timing did not close")
            # ps relative to the rising clock at chip. Exclude external trip.
            # Use the STA early/late arrival, rounded outward to integer ps.
            table[f"{k}{i}{b}"] = [
                -deadline.ps(-arc["early_ns"]),
                arc["sdfmix_delay_ps"],
                deadline.ps(arc["late_ns"]),
            ]
        out[corner] = table
    return out


def forecast_at(record, candidate, corner):
    table = record["arcs"][corner]
    preds = []
    for tick, pc, k, pin, b in candidate["edges"]:
        start = tick * T + T // 2
        lo, model, hi = table[f"{k}{pin}{b}"]
        preds.append([k, pin, b, start + lo, start + model, start + hi, pc])
    return preds


def receiver(points, initial, events, delay_ps):
    # delay_ps: time of input at chip relative to peer schedule. Add 10 ns
    # per leg between peer and chip; translate outputs back to peer time.
    from itertools import groupby

    oe, out = initial
    changes = [(t * T, -1, h, d) for t, h, d in points]
    changes.extend((t + 20000 - delay_ps, k, p, b) for t, k, p, b in events)
    rows = []
    for t, group in groupby(sorted(changes), key=lambda e: e[0]):
        for _, k, p, b in group:
            if k == -1:
                h, d = p, b
            elif k == 0:
                oe = oe & ~(1 << p) | (b << p)
            else:
                out = out & ~(1 << p) | (b << p)
        rows.append((Fraction(t, 1000), h, d, (h & ~oe) | (out & oe), oe, out))
    return rows


def inputs_safe(repo, eng, points):
    sys.path.insert(0, str(repo / "experiments/pin-deadlines"))
    import deadline

    for a, b in zip(points, points[1:]):
        for pin in range(4):
            if (a[1] ^ b[1]) & (1 << pin):
                for v in deadline.views().values():
                    p = v["inputs"][eng][pin][pin][("fall", "rise")[(b[1] >> pin) & 1]]
                    check(p["hold_ns"] < 6 and p["setup_ns"] > -6, "aperture")


def make(repo, archive, role, outdir, count=N):
    Engine = runpy.run_path(str(repo / "test/build7_reference/model.py"))["Engine"]
    eng = ENGINES[role]
    image = archive / "experiments/build7/receive_eight/handins" / role / "image.hex"
    words = [int(w, 16) for w in image.read_text().split()]
    record = dict(
        role=role,
        engine=eng,
        words=len(words),
        image=digest(image),
        first_owner=owner(len(words), eng),
        cases=[],
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        for index in range(count):
            inputs.prepare(archive, seed(role, index), role, path)
            points = host(path / "host.txt")
            if index == 0:
                inputs_safe(repo, eng, points)
            initial, edges = execute(Engine, words, points, eng)
            case = dict(
                index=index,
                host=digest(path / "host.txt"),
                expected=digest(path / "expect.json"),
                initial=initial,
                edges=edges,
                cycles=points[-1][0],
            )
            record["cases"].append(case)
    record["arcs"] = coefficients(
        repo, eng, [e for x in record["cases"] for e in x["edges"]]
    )
    raw = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / (role + ".json.xz")).write_bytes(lzma.compress(raw, preset=4))
    print(
        role,
        count,
        "cases;",
        sum(len(c["edges"]) for c in record["cases"]),
        "changes",
        sha256(raw).hexdigest(),
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--role", choices=list(ENGINES))
    p.add_argument("--count", type=int, default=N)
    a = p.parse_args()
    for role in [a.role] if a.role else ENGINES:
        make(a.repo.resolve(), a.archive.resolve(), role, a.out, a.count)
