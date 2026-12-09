# SPDX-License-Identifier: Apache-2.0
"""Run both early request gaps on the final netlist with propagation delays."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess

from experiments.build7.blind import run as base
from experiments.build7.census.views import extract
from examples.build7.bridge.firmware import DATA, spi_target, uart_forwarder

HERE = Path(__file__).resolve().parent


def run(root, corner, meta):
    folder = root / corner
    folder.mkdir()
    sdf = root / "views" / (corner + ".sdf")
    base.require(base.digest(sdf.read_bytes()) == meta["adapted"], "delay hash")
    args = ["vvp", root / "timed.vvp", f"+SDF={sdf}"]
    for engine, name, words in [(2, "spi", spi_target()), (3, "uart", uart_forwarder(DATA))]:
        (folder / f"{name}.hex").write_text("".join(f"{w:04x}\n" for w in words))
        args.append(f"+N{engine}={len(words)}")
    with (folder / "log").open("w") as log:
        subprocess.run(
            args, cwd=folder, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900
        )
    log = (folder / "log").read_text()
    warnings = [
        line
        for line in log.splitlines()
        if any(w in line.lower() for w in ("warning", "error", "fatal", "unable to"))
    ]
    base.require("PASS engines active" in log, "final status")
    base.require(
        len(warnings) == meta["skipped_sections"]
        and all(x.endswith("TIMINGCHECK not supported.") for x in warnings),
        "SDF log",
    )
    print(corner, "recorded", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    root = parser.parse_args().out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    views = root / "views"
    extract(views)
    manifest = json.loads((views / "inputs.json").read_text())
    base.extract_models(Path(os.environ["B7_PHYSICAL"]), root, True)
    sources = [
        root / base.RAM[0],
        views / "sram.v",
        *(root / p for p in base.CELLS),
        views / "gates.v",
    ]
    for path in sources:
        base.require(base.digest(path.read_bytes()) == manifest["inputs"][path.name], path.name)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-gspecify",
            "-ginterconnect",
            "-Tmax",
            "-s",
            "timed_tb",
            "-I",
            base.LOADER.parent,
            "-o",
            root / "timed.vvp",
            *sources,
            HERE / "timed_tb.sv",
        ],
        check=True,
    )
    with ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(run, root, corner, meta) for corner, meta in manifest["views"].items()]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    main()
