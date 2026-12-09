# SPDX-License-Identifier: Apache-2.0
"""Recover Linux measurements, check bus histories, and compare models."""

import argparse
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from ..blind.run import ROOT, FREEZE, save, digest, require, check_inputs
from ..census.bench import image
from ..live_data.verify import unpack
from . import firmware as fw
from .pincheck import verify as wire

OUT = ROOT / "results/build7/driver_matrix"
HERE = Path(__file__).resolve().parent
NAMES = [d + "-121" for d in fw.DRIVERS] + ["ds1621-6", "lm77-6"]
FILES = (
    "pins.csv",
    "exchanges.jsonl",
    "linux-console.log",
    "sim.log",
    "target.hex",
    "watch.hex",
    "qemu.log",
)


def samples(folder, d):
    log = (folder / "linux-console.log").read_text()
    require(
        "Linux version 6.12.0 " in log
        and f"MATRIX_DRIVER {d}\n" in log
        and "MATRIX_GUEST_COMPLETE\nMATRIX_GUEST_EXIT 0" in log
        and not any(
            x in log
            for x in [
                "MATRIX_FIXTURE_ERROR",
                "Oops:",
                "Kernel panic",
                "BUG:",
                "WARNING:",
            ]
        ),
        d,
    )
    require(not (folder / "qemu.log").read_bytes(), "guest stderr")
    address = fw.profile(d)[0]
    expected = f"Kernel command line: console=ttyAMA0 rdinit=/init panic=1 -- {d} {address} {len(fw.phases(d))} {folder.name.split('-')[1]}"
    require(
        [line for line in log.splitlines() if line.startswith("Kernel command line:")]
        == [expected],
        "wrong boot arguments",
    )
    rows = []
    for s in log.splitlines():
        if not s.startswith("MATRIX_SAMPLE"):
            continue
        match = re.fullmatch(
            r"MATRIX_SAMPLE (\d+) errno=(\d+)(?: value=(-?\d+))? ms=(\d+)", s
        )
        require(match is not None, s)
        num, err, temp, stamp = match.groups()
        require(
            int(num) == len(rows) + 1 and bool(int(err)) == (temp is None),
            "sysfs result",
        )
        if rows:
            require(int(stamp) - last >= 8100, "early read")
        last = int(stamp)
        rows.append(dict(errno=int(err), mC=None if temp is None else int(temp)))
    require(len(rows) == len(fw.phases(d)), "missing read")
    return rows


def evaluate(root):
    check_inputs()
    manifest = json.loads((OUT / "guest.json").read_text())
    for name, expected in manifest["sources"].items():
        require(
            digest((HERE / name).read_bytes()) == expected,
            f"guest input changed {name}",
        )
    require(
        digest((OUT / "kernel.config").read_bytes())
        == manifest["guest"]["kernel/.config"],
        "kernel configuration",
    )
    cases = {}
    for name in NAMES:
        driver, code = name.split("-")
        a, b = (root / m / name for m in ("rtl", "gates"))
        for f in FILES:
            if f != "linux-console.log":
                require(
                    (a / f).read_bytes() == (b / f).read_bytes(), f"{name} mismatch {f}"
                )
        tx, watch = fw.target(driver), fw.watcher(driver)
        require(
            (a / "target.hex").read_text() == image(tx)
            and (a / "watch.hex").read_text() == image(watch),
            "program mismatch",
        )
        require(
            (a / "sim.log").read_text() == f"READY {len(tx)} {len(watch)}\n", "readback"
        )
        readings = samples(a, driver)
        require(readings == samples(b, driver), "Linux behavior differs")
        pins = wire(a)
        require(pins["timing_ns"]["scl_low_min"] == 1320, "wrong bench")
        require(len(pins["measurements"]) == len(readings), "measurement count")
        for j, (p, x) in enumerate(zip(pins["measurements"], readings)):
            require(p["phase"] == j + 1, "phase")
            p.update(x)
        require(
            readings[0] == readings[1] and readings[0]["errno"] == 0, "stale comparison"
        )
        require(
            readings[0] != readings[2] and not readings[2]["errno"], "changed normal"
        )
        require(all(r == readings[2] for r in readings[2::2]), "recovery differs")
        cases[name] = dict(
            **pins,
            adapter_errno=int(code),
            target_words=len(tx),
            watcher_words=len(watch),
            trace_sha256=digest((a / "pins.csv").read_bytes()),
        )
    for d in ("lm77", "ds1621"):
        require(
            cases[d + "-121"]["trace_sha256"] == cases[d + "-6"]["trace_sha256"],
            "errno control changed bus",
        )
        for n in (121, 6):
            # C signed division truncates toward zero. Closest division rounds ties away from zero.
            predicted = (
                -((n // 16 * 625 + 5) // 10) if d == "ds1621" else -(n // 8 * 500)
            )
            r = cases[f"{d}-{n}"]["measurements"][7]
            require(
                r["mC"] == predicted and r["errno"] == 0 and r["rx"] is None,
                "unexpected conversion",
            )
    primary = [cases[d + "-121"] for d in fw.DRIVERS]
    faults = [m for c in primary for m in c["measurements"][1::2]]
    return dict(
        netlist_sha256=FREEZE["netlist"],
        linux="6.12.0",
        cases=cases,
        primary=dict(
            drivers=len(primary),
            faults=len(faults),
            numeric=sum(m["errno"] == 0 for m in faults),
            errors=sum(m["errno"] != 0 for m in faults),
            alarms=sum(c["alarms"] for c in primary),
            normal_recoveries=sum(c["recoveries"] for c in primary),
            marked_reads=sum(c["marked_reads"] for c in primary),
            transfers_per_model=sum(c["exchanges"] for c in primary),
        ),
    )


def pack(folder):
    OUT.mkdir(parents=True, exist_ok=True)
    report = evaluate(folder)
    with ZipFile(OUT / "traces.zip", "x", ZIP_DEFLATED, compresslevel=9) as z:
        for name in NAMES:
            for model in ("rtl", "gates"):
                for f in FILES:
                    path = folder / model / name / f
                    z.write(path, path.relative_to(folder))
    save(OUT / "report.json", report)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pack", type=Path)
    args = ap.parse_args()
    if args.pack:
        pack(args.pack)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        unpack(OUT / "traces.zip", root)
        report = evaluate(root)
        require(
            json.loads((OUT / "report.json").read_text()) == report, "matrix mismatch"
        )
        print(
            "Checked",
            len(NAMES),
            "paired boots including two errno controls.",
            report["primary"],
        )


if __name__ == "__main__":
    main()
