# SPDX-License-Identifier: Apache-2.0
"""Compare stock and patched Linux guests using the original Build 7 pin decoder."""

import argparse
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from . import verify as matrix
from ..blind.run import digest, require, save

OUT = matrix.OUT / "repair"
MODELS = ("rtl", "gates")
# On failure, a refresh stops before these limit and alarm register reads.
SKIPPED = {"ds1621": ["a2", "a1"], "lm77": ["03", "04", "05", "02", "00"]}
INPUTS = ["build_repair.sh", *(f"patches/{d}.patch" for d in SKIPPED)]
GUEST = ("kernel/Image", "kernel/.config", "guest.cpio.gz")


def sha(path):
    return digest(path.read_bytes())


def exchanges(folder):
    return [json.loads(line) for line in (folder / "exchanges.jsonl").read_text().splitlines()]


def transitions(folder):
    for line in (folder / "pins.csv").read_text().splitlines()[1:]:
        ns, state = line.split(",", 1)
        yield int(ns), state


def compare_bus(before, after, driver):
    """Remove only the transfers skipped by early return, preserving every other edge."""
    rows = exchanges(before)
    (idx,) = [i for i, row in enumerate(rows) if row["rx"] is None]
    stop = idx + 1 + len(SKIPPED[driver])
    omitted = rows[idx + 1 : stop]
    require([r["tx"] for r in omitted] == SKIPPED[driver], "unexpected register order")
    require(
        all(r["phase"] == 8 and not r["mark"] and r["n"] == 2 for r in omitted),
        "skipped a measurement",
    )
    start, end = rows[idx]["ns"], omitted[-1]["ns"]
    shift = end - start
    suffix = [dict(r, seq=r["seq"] - len(omitted), ns=r["ns"] - shift) for r in rows[stop:]]
    require(rows[: idx + 1] + suffix == exchanges(after), "other transfers changed")
    expected = [
        (ns if ns <= start else ns - shift, state)
        for ns, state in transitions(before)
        if ns <= start or ns > end
    ]
    require(expected == list(transitions(after)), "other edges changed")
    return dict(skipped_registers=SKIPPED[driver], removed_ns=shift, nack_end_ns=start)


def check_stock(original, stock):
    """Allow guest timestamps to vary while requiring identical bus and firmware files."""
    report = matrix.evaluate(original)
    require(report == json.loads((matrix.OUT / "report.json").read_text()), "original mismatch")
    require(matrix.evaluate(stock) == report, "stock replay mismatch")
    for model in MODELS:
        for name in matrix.NAMES:
            for f in matrix.FILES:
                if f != "linux-console.log":
                    path = Path(model) / name / f
                    require(
                        (original / path).read_bytes() == (stock / path).read_bytes(),
                        f"stock replay changed: {path}",
                    )
    return report


def compare(original, stock, patched):
    baseline = check_stock(original, stock)
    fixes = {}
    primary = dict.fromkeys(baseline["primary"], 0)
    for name in matrix.NAMES:
        driver, code = name.split("-")
        a, b = (patched / model / name for model in MODELS)
        old = stock / "rtl" / name
        for f in matrix.FILES:
            if f == "linux-console.log":
                continue
            require((a / f).read_bytes() == (b / f).read_bytes(), f"{name} model mismatch: {f}")
            if driver not in SKIPPED or f not in ("pins.csv", "exchanges.jsonl"):
                require((a / f).read_bytes() == (old / f).read_bytes(), f"{name} changed: {f}")
        before = matrix.samples(old, driver)
        after = matrix.samples(a, driver)
        require(after == matrix.samples(b, driver), f"{name} Linux model mismatch")
        pins = matrix.wire(a)
        if code == "121":  # ENXIO boots are controls, outside the primary counts.
            faults = after[1::2]
            primary["drivers"] += 1
            primary["faults"] += len(faults)
            primary["numeric"] += sum(r["errno"] == 0 for r in faults)
            primary["errors"] += sum(r["errno"] != 0 for r in faults)
            primary["alarms"] += pins["alarms"]
            primary["normal_recoveries"] += sum(r == before[2] for r in after[2::2])
            primary["marked_reads"] += pins["marked_reads"]
            primary["transfers_per_model"] += pins["exchanges"]
        if driver not in SKIPPED:
            require(before == after, f"{name} regression")
            continue

        require(
            after == before[:7] + [dict(errno=int(code), mC=None)] + before[8:],
            f"{name} expected only the NACK result to change",
        )
        require(
            pins["alarm_phases"] == baseline["cases"][name]["alarm_phases"], f"{name} alarm history"
        )
        fixes[name] = dict(
            before_mC=before[7]["mC"],
            after_errno=after[7]["errno"],
            recovery_mC=after[8]["mC"],
            trace_sha256=sha(a / "pins.csv"),
            **compare_bus(old, a, driver),
        )

    for driver in SKIPPED:
        require(
            fixes[f"{driver}-121"]["trace_sha256"] == fixes[f"{driver}-6"]["trace_sha256"],
            f"{driver} errno control changed the bus",
        )
    return dict(
        netlist_sha256=baseline["netlist_sha256"],
        linux=baseline["linux"],
        stock=baseline["primary"],
        patched=primary,
        changes=fixes,
    )


def provenance(root):
    original = json.loads((matrix.OUT / "guest.json").read_text())
    builds = json.loads((root / "guests.json").read_text())
    for f in GUEST:
        require(builds["stock"][f] == original["guest"][f], f"stock {f}")
        changed = builds["stock"][f] != builds["patched"][f]
        require(changed == (f == "kernel/Image"), f"unexpected guest identity: {f}")
    sources = {}
    for line in (root / "driver-hashes.txt").read_text().splitlines():
        value, path = line.split()
        require(re.fullmatch("[0-9a-f]{64}", value) and path not in sources, "driver hash")
        sources[path] = value
    require(set(sources) == {f"drivers/hwmon/{d}.c" for d in SKIPPED}, "patched sources")
    for d in SKIPPED:
        require(sources[f"drivers/hwmon/{d}.c"] != original["drivers"][d], "unchanged source")
    return dict(
        guests=builds, patched_sources=sources, inputs={f: sha(matrix.HERE / f) for f in INPUTS}
    )


def pack(archive, stock, patched):
    builds = {}
    with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=9) as z:
        for label, root in (("stock", stock), ("patched", patched)):
            builds[label] = {f: sha(root.parent / f) for f in GUEST}
            for model in MODELS:
                for name in matrix.NAMES:
                    for f in matrix.FILES:
                        path = root / model / name / f
                        z.write(path, Path(label) / path.relative_to(root))
        z.writestr("guests.json", json.dumps(builds, sort_keys=True))
        z.write(patched.parent / "kernel/driver-hashes.txt", "driver-hashes.txt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", nargs=2, type=Path, metavar=("STOCK", "PATCHED"))
    args = parser.parse_args()
    archive = OUT / "traces.zip"
    receipt = OUT / "report.json"
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = archive
        if args.pack:
            require(not archive.exists() and not receipt.exists(), "already packaged")
            source = root / "captures.zip"
            pack(source, *args.pack)

        matrix.unpack(matrix.OUT / "traces.zip", root / "original")
        matrix.unpack(source, root)
        report = compare(root / "original", root / "stock", root / "patched")
        report.update(provenance(root), traces_sha256=sha(source))
        if args.pack:
            OUT.mkdir(parents=True, exist_ok=True)
            with archive.open("xb") as out:
                out.write(source.read_bytes())
            save(receipt, report)
        require(report == json.loads(receipt.read_text()), "repair report changed")
        print(
            "Checked both kernels on RTL and gates, including both errno controls.",
            report["patched"],
        )


if __name__ == "__main__":
    main()
