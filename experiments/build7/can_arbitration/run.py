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
from .check import verify, read

HERE = Path(__file__).resolve().parent


def wire(identifier, data, bad=False):
    # Peer reference uses polynomial long division over the entire message.
    message = (identifier << 15) | (1 << 8) | data
    rem = message << 15
    while rem.bit_length() > 15:
        rem ^= 0xC599 << (rem.bit_length() - 16)
    bits = f"{message:027b}{rem ^ int(bad):015b}"
    stuffed = ""
    for bit in bits:
        stuffed += bit
        if stuffed.endswith(bit * 5):
            stuffed += "1" if bit == "0" else "0"
    return stuffed


def traffic(alternate):
    def contest(launch, identifier, data, bad=False):
        bits = wire(identifier, data, bad)
        return f"contend({launch},{len(bits)},64'b{bits});"

    a, b, c, d = (0xAB, 0x33, 0xDC, 0x08) if alternate else (0x11, 0xA1, 0x5A, 0xCD)
    gap = "#(18*BIT_PS);"
    retry = "local_frame(0,1);"
    return [
        contest(0, 0x223, a),
        gap,
        contest(1, 0x155, b),
        retry,
        gap,
        contest(1, 0x554, c),
        retry,
        gap,
        contest(0, 0x258, 0xC7, bad=True),
        gap,
        contest(1, 0x755, 0x32),
        gap,
        "local_frame(1,0);",
        retry,
        gap,
        contest(1, 0x455, 0x20, bad=True),
        retry,
        gap,
        contest(0, 0x123, d),
        gap,
        "local_frame(1,1);",
    ]


def setup(folder, alternate):
    program = []
    for i, (route, image) in enumerate(images()):
        if i == 2:
            program.append("loader_frame(0,3,4'hf);")
        program.append(f"configure({i},16'h{route:04x});")
        program.append(f'upload({i},"engine{i}.hex",{len(image.words)});')
        (folder / f"engine{i}.hex").write_text("".join(f"{w:04x}\n" for w in image.words))
    (folder / "setup.vh").write_text("\n".join(program) + "\n")
    (folder / "traffic.vh").write_text("\n".join(traffic(alternate)) + "\n")


def simulate(root, mode, alternate, meta=None):
    folder = root / mode
    folder.mkdir()
    setup(folder, alternate)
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
    decoded, _ = verify(read(folder / "events.csv"), alternate)
    print(mode, len(decoded), "frames verified", flush=True)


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
