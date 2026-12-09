# SPDX-License-Identifier: Apache-2.0
"""Collect matched SPI controller captures from the registered RTL and hosted gates."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess

from ..blind import run as rig
from .firmware import image

HERE = Path(__file__).resolve().parent
CASES = ("base", "changed", "pulse", "missed", "early19", "later21")
OFFSETS = {"early19": 19, "later21": 21}


def fixture(delay_ns):
    # Vary only the target's launch time in a temporary testbench copy.
    source = (HERE / "pins_tb.sv").read_text()
    marker = "#20000; drive=2;"
    rig.require(source.count(marker) == 1, "target launch site")
    return source.replace(marker, f"#{delay_ns * 1000}; drive=2;")


def compile_model(folder, archive, gates, delay_ns):
    folder.mkdir()
    rig.extract_models(archive, folder, gates)
    sources = [folder / name for name in rig.RAM]
    if gates:
        sources.extend(folder / name for name in (*rig.CELLS, rig.NET))
    else:
        sources.extend(rig.ROOT / "src" / name for name in rig.RTL)
    (folder / "pins_tb.sv").write_text(fixture(delay_ns))
    with (folder / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-DFUNCTIONAL",
                "-s",
                "pins_tb",
                "-I",
                rig.LOADER.parent,
                "-I",
                rig.ROOT / "src",
                "-o",
                "pins.vvp",
                *sources,
                "pins_tb.sv",
            ],
            cwd=folder,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )


def simulate(folder, case):
    work = folder.parent / case
    work.mkdir()
    args = [
        "vvp",
        folder / "pins.vvp",
        "+ALL",
        f"+CASE={0 if case in OFFSETS else CASES.index(case)}",
    ]
    for mode in range(4):
        code = image(mode)
        (work / f"{mode}.hex").write_text(code)
        args.append(f"+N{mode}={len(code.splitlines())}")
    with (work / "simulation.log").open("w") as log:
        subprocess.run(
            args, cwd=work, stdout=log, stderr=subprocess.STDOUT, timeout=900, check=True
        )
    print(f"{folder.parent.name} {case} completed", flush=True)


def run(out, archive, jobs):
    rig.check_inputs()
    out.mkdir(parents=True, exist_ok=False)
    for model in ("rtl", "gates"):
        folder = out / model
        folder.mkdir()
        folders = {}
        for delay in (20, 19, 21):
            folders[delay] = folder / f"launch{delay}"
            compile_model(folders[delay], archive, model == "gates", delay)
        with ThreadPoolExecutor(jobs) as pool:
            tasks = [pool.submit(simulate, folders[OFFSETS.get(c, 20)], c) for c in CASES]
            for task in tasks:
                task.result()
    from .check import compare_pair

    for case in CASES:
        for mode in range(4):
            paths = [out / m / case / f"{mode}.csv" for m in ("rtl", "gates")]
            compare_pair(*paths, case, mode)
    print("All individual signal histories matched, including timestamps")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--physical", type=Path, default=os.environ.get("B7_PHYSICAL"))
    cli.add_argument("--jobs", type=int, default=4)
    args = cli.parse_args()
    if not args.physical:
        cli.error("supply --physical or set B7_PHYSICAL")
    run(args.out.resolve(), args.physical, args.jobs)
