# SPDX-License-Identifier: Apache-2.0
"""Replay nominal and stretched Fast-mode reads on three propagation views."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from ..blind import run as base
from ..census.views import extract
from ..i2c_controller.decode import require
from .decode import controls, decode, load
from .firmware import combined
from .run import VARIANTS

HERE = Path(__file__).resolve().parent
PEER = HERE.parent / "i2c_controller/peer_tb.sv"
DEFAULT = base.ROOT / "results/build7/i2c_fast_delay"
MANIFEST = base.ROOT / "results/build7/census/delay-inputs.json"


def bench():
    """Use the same target and host. Save event time in ps, after delta settling."""
    text = PEER.read_text()

    def change(a, b, count=1):
        nonlocal text
        require(text.count(a) == count, "changed fixture: " + a)
        text = text.replace(a, b)

    change(
        "    time origin;",
        """    time origin;
    reg [8*1024-1:0] sdf_path;
    initial begin
        if (!$value$plusargs("SDF=%s",sdf_path)) $fatal(1,"missing SDF");
        $sdf_annotate(sdf_path,dut);
    end""",
    )
    change("origin=$time;", "origin=$rtoi($realtime*1000+0.5);")
    change("$time-origin", "($rtoi($realtime*1000+0.5)-origin)", 2)
    change('"ns,', '"ps,', 2)
    change("#0.001;", "#0;")
    return text


def digest(path):
    return base.digest(path.read_bytes())


def prepare(folder):
    base.check_inputs()
    folder.mkdir(parents=True, exist_ok=False)
    views = folder / "views"
    extract(views)
    base.extract_models(Path(os.environ["B7_PHYSICAL"]), folder, True)
    meta = json.loads(MANIFEST.read_text())
    inputs = [
        folder / base.RAM[0],
        views / "sram.v",
        *(folder / f for f in base.CELLS),
        views / "gates.v",
    ]
    for s in inputs:
        require(digest(s) == meta["inputs"][s.name], s.name)
    (folder / "peer_tb.sv").write_text(bench())
    with (folder / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-gspecify",
                "-ginterconnect",
                "-Tmax",
                "-s",
                "peer_tb",
                "-I",
                base.LOADER.parent,
                "-I",
                base.ROOT / "src",
                "-o",
                "trial.vvp",
                *inputs,
                "peer_tb.sv",
            ],
            cwd=folder,
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )


def simulate(root, corner, image, trial, stretch=False):
    path = root / trial / corner
    path.mkdir(parents=True, exist_ok=False)
    sdf = root / "views" / (corner + ".sdf")
    meta = json.loads(MANIFEST.read_text())["views"][corner]
    require(digest(sdf) == meta["adapted"], "propagation annotation")
    (path / "image.hex").write_text(image)
    size = len(image.splitlines())
    with (path / "log").open("w") as log:
        subprocess.run(
            [
                "vvp",
                root / "trial.vvp",
                f"+SIZE={size}",
                "+NACK=0",
                f"+STRETCH={int(stretch)}",
                "+ALT=0",
                "+RESPONSE=403",
                f"+SDF={sdf}",
            ],
            cwd=path,
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=1800,
        )
    print(trial, corner, "finished", flush=True)


def cases():
    for variant, (guard, adaptive) in VARIANTS.items():
        image = "".join(f"{word:04x}\n" for word in combined(guard, adaptive=adaptive))
        for stretched in (False, True):
            trial = ("adaptive" if adaptive else f"guard{guard}") + (
                "_stretch" if stretched else ""
            )
            case = "stretched" if stretched else "combined"
            for corner in json.loads(MANIFEST.read_text())["views"]:
                yield trial, variant, case, corner, image


def collect(work, out):
    """Retain the two raw traces and a compact simulator diagnostic for each run."""
    require((work / "peer_tb.sv").read_text() == bench(), "peer changed")
    require((work / "views/inputs.json").read_bytes() == MANIFEST.read_bytes(), "delay manifest")
    out.mkdir(parents=True, exist_ok=False)
    with ZipFile(out / "captures.zip", "x") as archive:
        for trial, variant, case, corner, image in cases():
            src = work / trial / corner
            dst = Path(variant) / case / corner
            require((src / "image.hex").read_text() == image, "loaded firmware")
            meta = json.loads(MANIFEST.read_text())["views"][corner]
            require(digest(work / "views" / (corner + ".sdf")) == meta["adapted"], "SDF")
            lines = (src / "log").read_text().splitlines()
            warnings = [s for s in lines if "warning" in s.lower()]
            require(
                len(warnings) == meta["skipped_sections"]
                and all(s.endswith("TIMINGCHECK not supported.") for s in warnings),
                "delay warning",
            )
            require(
                not any("error" in s.lower() or "fatal" in s.lower() for s in lines),
                "simulation failure",
            )
            status = f"verified_words={len(image.splitlines())} arms=1 engine=0"
            require(lines.count(status) == 1, "readback")
            for name in ("pins.csv", "loader.csv"):
                archive.writestr(
                    ZipInfo((dst / name).as_posix()),
                    (src / name).read_bytes(),
                    compress_type=ZIP_DEFLATED,
                )
            archive.writestr(
                ZipInfo((dst / "diagnostics.txt").as_posix()),
                f"{len(warnings)} TIMINGCHECK not supported.\n{status}\n",
            )
    base.save(out / "result.json", grade(out))


def extra_edges(folder, stretched):
    """Inspect actual drive changes, including ones masked by a second low driver."""
    rows, _ = load(folder)
    changes = []
    rises = []
    falls = []
    fall = None
    release = None
    for a, b in zip(rows, rows[1:]):
        if (a.pads ^ b.pads) & 2:
            if b.pads & 2:
                rises.append(b.ns)
                if a.drive & 2:
                    release = b.ns
            else:
                fall = b.ns
                falls.append(fall)
        if not b.pads & 2 and (a.oe ^ b.oe | a.drive ^ b.drive) & 1:
            changes.append(b.ns - fall)
    require(len(rises) == len(falls) == 56 and (release is not None) == stretched, "clock events")
    lows = [r - f for f, r in zip(falls, rises)]
    # Exclude only the pulse introducing Sr. Both setup intervals are
    # measured by the decoder, and neither is a clocked data bit.
    highs = [f - r for i, (r, f) in enumerate(zip(rises, falls[1:])) if i != 18]
    require(len(highs) == 54 and min(highs) >= 600 and min(lows) >= 1300, "clock widths")
    require(
        min(changes) >= 0 and max(changes) <= 900, "SDA change outside allowed low-phase window"
    )
    result = {
        "all_bit_high_ns": [float(min(highs)), float(max(highs))],
        "all_low_ns": [float(min(lows)), float(max(lows))],
        "first_data_change_ns": float(min(changes)),
        "last_data_change_ns": float(max(changes)),
    }
    if stretched:
        i = rises.index(release)
        result.update(
            stretch_high_ns=float(falls[i + 1] - release),
            stretch_interval_ns=float(release - rises[i - 1]),
            post_stretch_interval_ns=float(rises[i + 1] - release),
        )
    return result


def grade(out):
    """Re-extract only the named recordings, never caller-supplied archive paths."""
    with TemporaryDirectory() as tmp, ZipFile(out / "captures.zip") as archive:
        expected = []
        for _, variant, case, corner, _ in cases():
            for name in ("pins.csv", "loader.csv", "diagnostics.txt"):
                path = Path(variant) / case / corner / name
                expected.append(path.as_posix())
                dst = Path(tmp) / path
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(archive.read(path.as_posix()))
        require(sorted(expected) == sorted(archive.namelist()), "unexpected recordings")
        return measure(Path(tmp))


def measure(out):
    base.check_inputs()
    meta = json.loads(MANIFEST.read_text())
    receipt = json.loads((MANIFEST.parent.parent / "hx711-sdf.json").read_text())
    require(digest(MANIFEST) == receipt["input_manifest_sha256"], "delay manifest")
    measurements = {}
    for _, variant, case, corner, image in cases():
        path = out / variant / case / corner
        words = len(image.splitlines())
        count = meta["views"][corner]["skipped_sections"]
        require(
            (path / "diagnostics.txt").read_text()
            == f"{count} TIMINGCHECK not supported.\nverified_words={words} arms=1 engine=0\n",
            "loader or annotation diagnostics",
        )
        values = decode(path, case)
        values["mutations_detected"] = controls(path, case)
        values.update(extra_edges(path, case == "stretched"))
        require(values["rise_intervals"] == 55, "clock count")
        # Keep the initial failure as a regression control. The sole short
        # interval must be the one immediately following a target release.
        negative = variant == "fixed" and case == "stretched"
        expected_short = [values["post_stretch_interval_ns"]] if negative else []
        require(values["short_intervals_ns"] == expected_short, "unexpected overspeed result")
        values["meets_period_limit"] = not values["short_periods"]
        values["sha256"] = {
            name: digest(path / name) for name in ("pins.csv", "loader.csv", "diagnostics.txt")
        }
        key = measurements.setdefault(
            variant, dict(words=words, image_sha256=base.digest(image.encode()))
        )
        key.setdefault(case, {})[corner] = values
    return dict(
        timing=(
            "1 ps resolution with ideal pull-ups. The pin decoder checks protocol timing. "
            "The simulator models propagation, without cell setup or hold checks, "
            "electrical edges or board delays."
        ),
        manifest_sha256=digest(MANIFEST),
        peer_sha256=base.digest(bench().encode()),
        hosted_netlist_sha256=meta["inputs"][base.NET],
        views=meta["views"],
        measurements=measurements,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--run", type=Path, help="new work directory, requires B7_PHYSICAL and Icarus"
    )
    mode.add_argument("--collect", type=Path, help="collect completed simulations")
    parser.add_argument("--results", type=Path, default=DEFAULT, help="captured evidence directory")
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if args.run or args.collect:
        work = (args.run or args.collect).resolve()
        if args.results.exists():
            parser.error("use --results with a fresh directory for regenerated evidence")
        if args.run:
            prepare(work)
            with ThreadPoolExecutor(args.jobs) as pool:
                tasks = [
                    pool.submit(simulate, work, corner, image, trial, case == "stretched")
                    for trial, _, case, corner, image in cases()
                ]
                for task in tasks:
                    task.result()
        collect(work, args.results)
    result = grade(args.results)
    require(
        result == json.loads((args.results / "result.json").read_text()), "recorded measurements"
    )
    for variant, data in result["measurements"].items():
        for case in ("combined", "stretched"):
            mins = {corner: v["min_rise_period_ns"] for corner, v in data[case].items()}
            print(variant, case, "minimum rise interval (ns)", mins)


if __name__ == "__main__":
    main()
