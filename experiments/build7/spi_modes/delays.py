# SPDX-License-Identifier: Apache-2.0
"""Replay one SPI burst per mode at each of the three hosted delay corners."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from ..blind import run as base
from ..blind.run import require
from ..census.views import extract
from .decode import SCK, controls, decode, read, transitions
from .firmware import image

HERE = Path(__file__).resolve().parent
PEER = HERE / "pins_tb.sv"
DEFAULT = base.ROOT / "results/build7/spi_modes_delay"
MANIFEST = base.ROOT / "results/build7/census/delay-inputs.json"


def digest(path):
    return base.digest(path.read_bytes())


def manifest():
    base.check_inputs()
    receipt = json.loads((MANIFEST.parent.parent / "hx711-sdf.json").read_text())
    require(digest(MANIFEST) == receipt["input_manifest_sha256"], "delay manifest")
    return json.loads(MANIFEST.read_text())


def prepare(folder):
    """Rebuild and verify the registered netlist, cell models and delay files."""
    folder.mkdir(parents=True, exist_ok=False)
    extract(folder / "views")
    base.extract_models(Path(os.environ["B7_PHYSICAL"]), folder, True)


def compile_model(folder):
    views = folder / "views"
    meta = manifest()
    inputs = [
        folder / base.RAM[0],
        views / "sram.v",
        *(folder / f for f in base.CELLS),
        views / "gates.v",
    ]
    for src in inputs:
        require(digest(src) == meta["inputs"][src.name], src.name)
    (folder / PEER.name).write_bytes(PEER.read_bytes())
    with (folder / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-gspecify",
                "-ginterconnect",
                "-Tmax",
                "-s",
                "pins_tb",
                "-I",
                base.LOADER.parent,
                "-I",
                base.ROOT / "src",
                "-o",
                "trial.vvp",
                *inputs,
                PEER.name,
            ],
            cwd=folder,
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )


def programs():
    return {mode: image(mode) for mode in range(4)}


def simulate(folder, corner):
    """Annotate once, then use the public loader for each of four transfers."""
    out = folder / corner
    out.mkdir()
    sdf = folder / "views" / (corner + ".sdf")
    require(digest(sdf) == manifest()["views"][corner]["adapted"], "propagation annotation")
    sizes = []
    for mode, program in programs().items():
        (out / f"{mode}.hex").write_text(program)
        sizes.append(f"+N{mode}={len(program.splitlines())}")
    with (out / "log").open("w") as log:
        subprocess.run(
            ["vvp", folder / "trial.vvp", "+ALL", f"+SDF={sdf}", *sizes],
            cwd=out,
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=3600,
        )
    print(corner, "finished", flush=True)


def run(folder, jobs):
    compile_model(folder)
    with ThreadPoolExecutor(jobs) as workers:
        futures = [workers.submit(simulate, folder, c) for c in manifest()["views"]]
        for future in futures:
            future.result()


def diagnostic_lines():
    lines = []
    for mode, program in programs().items():
        words = len(program.splitlines())
        lines.extend(
            [
                f"mode={mode} verified={words} profile=0701",
                f"mode={mode} rx=5ce28136 halt=1 released=1",
            ]
        )
    return lines


def collect(work, out):
    """Keep raw pin changes, firmware readbacks and counts of skipped checks."""
    meta = manifest()
    require((work / PEER.name).read_bytes() == PEER.read_bytes(), "fixture changed")
    require((work / "views/inputs.json").read_bytes() == MANIFEST.read_bytes(), "delay manifest")
    out.mkdir(parents=True, exist_ok=False)
    with ZipFile(out / "captures.zip", "x") as archive:
        for corner, view in meta["views"].items():
            src = work / corner
            sdf = work / "views" / (corner + ".sdf")
            require(digest(sdf) == view["adapted"], "SDF")
            lines = (src / "log").read_text().splitlines()
            warnings = [line for line in lines if line.startswith("SDF WARNING:")]
            require(
                len(warnings) == view["skipped_sections"]
                and all(
                    f"/{corner}.sdf:" in line and line.endswith("TIMINGCHECK not supported.")
                    for line in warnings
                ),
                f"{corner} unexpected timing diagnostics",
            )
            reports = lines[len(warnings) : -1]
            require(
                lines[: len(warnings)] == warnings
                and reports == diagnostic_lines()
                and "$finish called at" in lines[-1],
                f"{corner} unexpected simulation output",
            )
            reports.append(f"{len(warnings)} TIMINGCHECK not supported.")
            archive.writestr(ZipInfo(f"{corner}/loader.txt"), "\n".join(reports) + "\n")
            for mode, program in programs().items():
                require((src / f"{mode}.hex").read_text() == program, "changed image")
                archive.writestr(
                    ZipInfo(f"{corner}/{mode}.csv"),
                    (src / f"{mode}.csv").read_bytes(),
                    compress_type=ZIP_DEFLATED,
                )
    base.save(out / "result.json", grade(out))


def verify_mode(path, mode):
    values = decode(path, mode)
    require(values["cpol"] == mode >> 1 and values["cpha"] == mode & 1, "wrong SPI mode")
    require(values["clocks"] == 32, "clock count")
    require(values["mosi"] == "03 AC 70 4D", "transmitted bytes")
    require(values["miso"] == "5C E2 81 36", "sampled bytes")
    require(not values["undriven_samples"], "missing peer drive")
    require(not values["miso_outside_launch_ps"], "unexpected peer transition")
    require(values["period_counts_ps"] == {"400000": 28}, "within-byte clock periods")
    # A functional trace has the right bytes too, but its clock edges all
    # coincide with exact 20 ns core ticks, 10 ns after the falling edge.
    edge_offsets = {(t - 10_000) % 20_000 for t in transitions(read(path), SCK)}
    require(0 not in edge_offsets, "unshifted functional clock edge")
    values["sck_offset_from_core_ps"] = sorted(edge_offsets)
    values["mutations_detected"] = controls(path, mode)
    values["capture_sha256"] = digest(path)
    return values


def grade(out):
    meta = manifest()
    measurements = {}
    with TemporaryDirectory() as tmp, ZipFile(out / "captures.zip") as archive:
        expected = []
        for corner, view in meta["views"].items():
            expected.append(f"{corner}/loader.txt")
            raw = archive.read(expected[-1])
            skipped = view["skipped_sections"]
            require(
                raw.decode().splitlines()
                == diagnostic_lines() + [f"{skipped} TIMINGCHECK not supported."],
                f"{corner} loader diagnostics",
            )
            modes = {}
            for mode in range(4):
                name = f"{corner}/{mode}.csv"
                expected.append(name)
                path = Path(tmp) / f"{mode}.csv"
                path.write_bytes(archive.read(name))
                modes[str(mode)] = verify_mode(path, mode)
            measurements[corner] = dict(modes=modes, loader_sha256=base.digest(raw))
        require(sorted(expected) == sorted(archive.namelist()), "recording list")

    for mode in range(4):
        signatures = {
            tuple(entry["modes"][str(mode)]["sck_offset_from_core_ps"])
            for entry in measurements.values()
        }
        require(len(signatures) == len(meta["views"]), "duplicate corner timing")

    return dict(
        scope=(
            "One nominal four-byte burst for each mode in each propagation view at 1 ps "
            "resolution. Icarus skips cell timing checks. The peer uses ideal digital levels."
        ),
        clock_hz=50_000_000,
        captures_sha256=digest(out / "captures.zip"),
        manifest_sha256=digest(MANIFEST),
        fixture_sha256=digest(PEER),
        hosted_netlist_sha256=meta["inputs"][base.NET],
        views=meta["views"],
        firmware={
            str(mode): dict(words=len(program.splitlines()), sha256=base.digest(program.encode()))
            for mode, program in programs().items()
        },
        measurements=measurements,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", type=Path, help="new work directory for Icarus and B7_PHYSICAL")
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
            run(work, args.jobs)
        collect(work, args.results)
    report = grade(args.results)
    require(report == json.loads((args.results / "result.json").read_text()), "saved measurements")
    for corner, values in report["measurements"].items():
        print(corner, len(values["modes"]), "modes, 32 clocks each, 400 ns within each byte")


if __name__ == "__main__":
    main()
