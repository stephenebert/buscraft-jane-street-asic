# SPDX-License-Identifier: Apache-2.0
"""Run the four-engine CAN arbitration test on the frozen chip."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess

from experiments.build7.blind import run as base
from experiments.build7.census.views import extract
from .firmware import images
from .check import read, verify
from ..can_arbitration.run import traffic

HERE = Path(__file__).resolve().parent


def setup(folder, alternate, misroute=False):
    program = []
    for i, (route, image) in enumerate(images()):
        if i == 2:
            if misroute:
                # Only the listen pin changes, from RXD (0) to our own TXD (5).
                route = (route & 0x0FFF) | 0x5000
            program.append("loader_frame(0,3,4'hf);")
        program.append(f"configure({i},16'h{route:04x});")
        program.append(f'upload({i},"engine{i}.hex",{len(image.words)});')
        (folder / f"engine{i}.hex").write_text("".join(f"{w:04x}\n" for w in image.words))
    (folder / "setup.vh").write_text("\n".join(program) + "\n")
    sequence = traffic(alternate)
    if misroute:
        sequence = sequence[:3]  # The same peer input up through the first race.
    (folder / "traffic.vh").write_text("\n".join(sequence) + "\n")


def simulate(root, mode, alternate, meta=None, misroute=False):
    folder = root / (("control-" if misroute else "") + mode)
    folder.mkdir()
    setup(folder, alternate, misroute)
    args = ["vvp", "can.vvp"]
    opts = ["-DFUNCTIONAL"]
    sources = [root / n for n in base.RAM]
    if mode == "rtl":
        sources += [base.ROOT / "src" / n for n in base.RTL]
    elif mode == "gates":
        sources += [root / n for n in (*base.CELLS, base.NET)]
    else:
        views = root / "views"
        opts = ["-gspecify", "-ginterconnect", "-Tmax"]
        sources = [
            root / base.RAM[0],
            views / "sram.v",
            *(root / p for p in base.CELLS),
            views / "gates.v",
        ]
        for path in sources:
            base.require(base.digest(path.read_bytes()) == meta["inputs"][path.name], path.name)
        sdf = views / (mode + ".sdf")
        base.require(base.digest(sdf.read_bytes()) == meta["views"][mode]["adapted"], "SDF")
        args.append(f"+SDF={sdf}")
    compilation = subprocess.run(
        [
            "iverilog",
            "-g2012",
            *opts,
            "-s",
            "can_tb",
            "-I",
            base.LOADER.parent,
            "-I",
            base.ROOT / "src",
            "-o",
            "can.vvp",
            *sources,
            HERE / "can_tb.sv",
        ],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    (folder / "compile.log").write_text(compilation.stdout)
    base.require(compilation.returncode == 0, f"{mode} compile failed, see compile.log")
    with (folder / "log").open("w") as log:
        subprocess.run(
            args, cwd=folder, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1800
        )
    log = (folder / "log").read_text()
    warnings = [
        line
        for line in log.splitlines()
        if any(w in line.lower() for w in ("warning", "error", "fatal", "unable to"))
    ]
    base.require("PASS engines active" in log, "final status")
    expected = meta["views"][mode]["skipped_sections"] if meta else 0
    base.require(
        len(warnings) == expected
        and all(x.endswith("TIMINGCHECK not supported.") for x in warnings),
        "simulation warnings",
    )
    if misroute:
        print(folder.name, "control recorded", flush=True)
        return
    frames, _ = verify(read(folder / "events.csv"), alternate)
    print(mode, len(frames), "frames verified", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--modes", nargs="+", default=["rtl", "gates", "timed"], choices=["rtl", "gates", "timed"]
    )
    parser.add_argument("--alternate", action="store_true", help="change only four peer payloads")
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    base.check_inputs()
    base.extract_models(Path(os.environ["B7_PHYSICAL"]), root, True)
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(simulate, root, m, args.alternate) for m in args.modes if m != "timed"]
        if not args.alternate:
            jobs += [
                pool.submit(simulate, root, m, False, misroute=True)
                for m in args.modes
                if m != "timed"
            ]
        if "timed" in args.modes:
            extract(root / "views")
            meta = json.loads((root / "views/inputs.json").read_text())
            jobs += [
                pool.submit(simulate, root, corner, args.alternate, meta)
                for corner in meta["views"]
            ]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    main()
