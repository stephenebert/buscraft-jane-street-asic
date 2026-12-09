# SPDX-License-Identifier: Apache-2.0
"""Audit saved trials and negative controls without rerunning gate simulations."""

import csv
import gzip
import hashlib
import json
from pathlib import Path
import os
from collections import Counter
from itertools import product
from dataclasses import astuple

import boundary
import check
import receiver
import run
import stress
import sweep
from stimulus import Trial, batch

if not __debug__:
    raise RuntimeError("Checks require assertions enabled")


def check_negative_controls(folder):
    """The checker should reject tampered outputs even for well-formed input."""
    schedule = json.loads((folder / "trials.json").read_text())
    first = schedule["trials"][0]
    with (folder / "pins.csv").open() as f:
        rows = [
            (int(r["ps"]), int(r["pads"], 16))
            for r in csv.DictReader(f)
            if int(r["ps"]) < schedule["spacing"]
        ]
    checks = {}

    def flip(name, start, stop, mask, reason):
        altered = [(t, v ^ mask if start <= t < stop else v) for t, v in rows]
        # Insert transitions even when the chosen interval is entirely quiet.
        for at in [start, stop]:
            before = next(v for t, v in reversed(rows) if t <= at)
            if not any(t == at for t, v in altered):
                altered.append((at, before ^ (mask if at == start else 0)))
        altered.sort(key=lambda row: row[0])
        try:
            check.decode(altered, first, False)
        except AssertionError as exc:
            assert reason in str(exc), (name, str(exc))
            checks[name] = str(exc)
        else:
            raise AssertionError("false pass: " + name)

    strobe = next(t for t, v in rows if v & 4)
    byte = next(t for t, v in rows if v & 64)
    done = next(t for t, v in rows if v & 128)
    flip("decoded bit", strobe + 5000, strobe + 15000, 8, "sample")
    flip("SRAM readback bit", byte + 45_000, byte + 75_000, 32, "wrong byte")
    flip("verdict at read", done + 30_000, done + 60_000, 64, "on-chip FCS decision")
    flip("glitch after verdict", done + 80_000, done + 110_000, 64, "verdict pulse count")
    return checks


def audit_capture(group, model, trials):
    d = Path(group) / model
    survey = group in ("boundary", "early", "late")
    single = group == "first" or survey
    programs = receiver.images()[: 1 if single else 4]
    for i, words in enumerate(programs):
        assert (d / f"{i}.hex").read_text() == run.image(words)
    spacing = 64_000_000 if single else 880_000_000
    edges, specs = batch(trials, spacing, {"early": -1, "late": 1}.get(group, 0))
    assert json.loads((d / "trials.json").read_text()) == dict(spacing=spacing, trials=specs)
    assert (d / "edges.txt").read_text() == "".join(f"{t} {v}\n" for t, v in edges)
    log = (d / "simulation.log").read_text().splitlines()
    count = sum(line.endswith("TIMINGCHECK not supported.") for line in log)
    if model in run.CORNERS:
        name = run.CORNERS[model]
        meta = run.META["views"][name]
        assert count == meta["skipped_sections"]
        assert run.sha(run.VIEWS / (name + ".sdf")) == meta["adapted"]
    else:
        assert count == 0
    assert f"PASS active={len(programs)} words={sum(map(len, programs))}" in log
    assert not any(
        word in line.lower()
        for line in log
        if not line.endswith("TIMINGCHECK not supported.")
        for word in ("error", "warning", "fatal", "unable")
    )
    outcomes = check.check(d, survey=survey, inspect_trial=1 if group == "limit" else None)
    if group == "limit":
        assert [v["decision"] for v in outcomes] == ["accept", "bad FCS", "accept"]
    summary = dict(pins_sha256=run.sha(d / "pins.csv"), results=outcomes)
    if group == "integrate":
        summary["negative_controls"] = check_negative_controls(d)
    if group == "boundary":
        for i in range(0, 80, 20):
            good = sum("failure" not in v for v in outcomes[i : i + 20])
            print(group, model, specs[i]["ppm"], specs[i]["jitter"], good, "/ 20")
    else:
        print(group, model, len(outcomes), "checked")
    return summary


def sweep_summary():
    """Read all 1,800 isolated RTL captures again rather than trusting pass counts."""
    with open("sweep.csv") as f:
        model = list(csv.DictReader(f))
    with open("isolated/observed.csv") as f:
        rtl = list(csv.DictReader(f))
    expected = list(product(sweep.JITTERS, sweep.RATES, (101, 505), sweep.PHASES))
    assert len(model) == len(rtl) == len(expected) == 1800
    totals = {}
    for i, (row, reference, (amp, rate, seed, phase)) in enumerate(zip(rtl, model, expected)):
        t = Trial(seed, phase, rate, amp)
        assert list(reference.values())[:5] == list(map(str, astuple(t)))
        assert int(row["index"]) == i
        raw = gzip.decompress(Path(f"isolated/{i:04}.csv.gz").read_bytes())
        assert hashlib.sha256(raw).hexdigest() == row["sha256"]
        edges, specs = batch([t], 64_000_000)
        stimuli, bits = [], []
        prev = 0
        for line in raw.splitlines()[1:]:
            time, pads, oe = line.split(b",")
            assert int(oe, 16) == 28
            current = int(pads, 16)
            if (prev ^ current) & 1:
                stimuli.append((int(time), current & 1))
            if current & 4 and not prev & 4:
                bits.append((current >> 3) & 1)
            prev = current
        assert stimuli == [(at + int(at % 20_000 == 10_000), v) for at, v in edges[:-1]]
        packet = bytes.fromhex(specs[0]["packet"])
        wire = [(v >> bit) & 1 for v in packet for bit in range(8)]
        first = next((k for k, (a, b) in enumerate(zip(bits, wire)) if a != b), None)
        if first is None and len(bits) != len(wire):
            first = min(len(bits), len(wire))
        assert (
            str(first if first is not None else "")
            == row["first_wrong"]
            == reference["first_wrong_bit"]
        )
        assert len(bits) == int(row["strobes"]) == int(reference["strobes"])
        totals.setdefault(amp, Counter())[rate] += int(first is None)
    print("Isolated RTL and model, by jitter (ps) and ppm", totals)
    return dict(
        matches=1800,
        passing=totals,
        shifted_edges=sum(int(r["aligned"]) for r in rtl),
        traces=run.sha(Path("isolated/observed.csv")),
        references=run.sha(Path("sweep.csv")),
    )


def output_edges(folder):
    """Compare all driven transitions independently of input-only log rows."""
    edges = []
    with (Path(folder) / "pins.csv").open() as f:
        for row in csv.DictReader(f):
            value = int(row["pads"], 16) & 0x1C
            if not edges or edges[-1][1] != value:
                edges.append((int(row["ps"]), value))
    return edges


def check_coincidences():
    events, _ = batch(boundary.profile(), 64_000_000)
    ties = [t for t, _ in events if t % 20_000 == 10_000]
    rtl = output_edges("boundary/rtl")
    gates = output_edges("boundary/gates")
    assert len(ties) == 4
    assert rtl == output_edges("late/rtl")
    assert gates == output_edges("early/gates")
    assert len(rtl) == len(gates)
    shifts = []
    for (t, v), (g, w) in zip(rtl, gates):
        assert v == w
        if t != g:
            assert t - g == 20_000
            assert any(g - tie in (60_000, 80_000) for tie in ties)
            shifts.append(dict(rtl_ps=t, gates_ps=g, pads=v))
    assert len(shifts) == 4
    return dict(coincident_ps=ties, shifted_transitions=shifts)


def main():
    run.rig.check_inputs()
    archive = Path(os.environ["B7_PHYSICAL"])
    assert run.sha(archive) == run.rig.FREEZE["physical_zip"]
    summary = dict(
        program_words=list(map(len, receiver.images())),
        physical=run.sha(archive),
        netlist=run.rig.FREEZE["netlist"],
        scripts={
            p.name: run.sha(p)
            for p in [*sorted(Path(".").glob("*.py")), Path("receive_tb.sv"), Path("PLAN.md")]
        },
    )
    for group, models, trials in [
        ("first", ["rtl", "gates"], run.standard()),
        ("limit", ["rtl", "gates"], stress.limit()),
        ("phases", ["rtl"], stress.phases()),
        ("integrate", ["rtl", "gates", *run.CORNERS], run.standard()),
        ("boundary", ["rtl", "gates", *run.CORNERS], boundary.profile()),
        ("early", ["rtl", "gates"], boundary.profile()),
        ("late", ["rtl", "gates"], boundary.profile()),
    ]:
        reports = {m: audit_capture(group, m, trials) for m in models}
        if "gates" in reports and group != "boundary":
            assert reports["rtl"]["pins_sha256"] == reports["gates"]["pins_sha256"], group
        summary[group] = reports
    summary["coincidences"] = check_coincidences()
    summary["sweep"] = sweep_summary()
    record = Path("verified.json")
    serialized = json.dumps(summary, indent=2, sort_keys=True) + "\n"
    if record.exists():
        assert record.read_text() == serialized
    else:
        record.write_text(serialized)
    print("All checks passed, including recorded failures in the jitter sweep.")


if __name__ == "__main__":
    main()
