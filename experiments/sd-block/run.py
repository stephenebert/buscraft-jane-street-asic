# SPDX-License-Identifier: Apache-2.0
"""Run a sector write/read over the public SPI pins."""

from pathlib import Path
from binascii import crc_hqx
from hashlib import shake_256
import sys
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from firmware import images  # noqa: E402
from decode import spi_trace, require  # noqa: E402
from experiments.build7.blind import run as base  # noqa: E402


def command(cmd, lba):
    body = bytes([64 | cmd]) + lba.to_bytes(4, "big")
    c = 0
    for v in body:
        c ^= v
        for _ in range(8):
            c = ((c << 1) ^ (0x12 if c & 128 else 0)) & 255
    return body + bytes([c | 1])


def transactions(seed, extended=False):
    def read(data):
        out = bytes.fromhex("ff 00 ff fe") + data + crc_hqx(data, 0).to_bytes(2, "big")
        return command(17, 7) + b"\xff" * len(out), out

    def write(data):
        packet = command(24, 7) + bytes.fromhex("ff ff ff fe") + data + b"\xff" * 6
        return packet, bytes.fromhex("ff 00") + b"\xff" * 516 + bytes.fromhex(
            "05 00 00 ff"
        )

    if extended:
        yield read(bytes(512))
    a = shake_256(seed.encode()).digest(512)
    yield write(a)
    for index, cmd in enumerate((17, 24)):
        yield command(cmd, 7 ^ (1 << (8 * index))) + b"\xff" * 2, bytes.fromhex("ff 20")
    yield read(a)
    if extended:
        yield read(a)
        b = bytes(range(256)) * 2
        yield write(b)
        yield read(b)


def prepare(folder, seed="sector-A", extra=False, half=1250000, phase=1):
    folder.mkdir(exist_ok=True, parents=True)
    code = images()
    for n, words in enumerate(code):
        (folder / f"e{n}.hex").write_text("".join(f"{w:04x}\n" for w in words))
    with (folder / "host.txt").open("w") as f:
        print(*map(len, code), half, phase, file=f)
        for tx, _ in transactions(seed, extra):
            print(len(tx), tx.hex(" "), file=f)


def compile_chip(folder, physical=None):
    if physical:
        base.extract_models(physical, folder, True)
        files = [folder / k for k in (*base.RAM, *base.CELLS, base.NET)]
    else:
        files = sorted((ROOT / "test/models/ihp").glob("*.v")) + [
            ROOT / "src" / f for f in base.RTL
        ]
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-s",
            "block_tb",
            "-I",
            base.LOADER.parent,
            "-o",
            folder / "chip",
            *files,
            HERE / "block.sv",
        ],
        check=True,
    )


def cases():
    # Each fresh image is identical. The long run has no reload between frames.
    yield "standard", "sector-A", False, 1
    for i in (1, 2, 3):
        yield f"phase{i}", f"sector-{i}", False, 1 + i * 5000
    yield "long", "sector-A", True, 1
    for name in ("functional", "fast", "typ", "slow"):
        yield name, "sector-A", False, 1


def compile_delayed(folder, physical):
    """Prepare the same three propagation models as the HX711 replay."""
    from experiments.build6.bench.views import prepare as adapt
    from zipfile import ZipFile
    from io import BytesIO
    import json
    import re

    require(__debug__, "the delay adapter needs assertions")
    with ZipFile(physical) as z:
        kit = z.read("build7-qualification.zip")
    require(
        base.digest(kit) == base.FREEZE["qualification_zip"],
        "wrong qualification archive",
    )
    inventory = json.loads(
        (ROOT / "results/build7/census/delay-inputs.json").read_bytes()
    )
    with ZipFile(BytesIO(kit)) as z:
        for model in (*base.CELLS, *base.RAM):
            category = "sg13cmos5l_sram" if model in base.RAM else "sg13cmos5l_stdcell"
            lib = folder / "libs" / category / "verilog"
            lib.mkdir(parents=True, exist_ok=True)
            (lib / model).write_bytes(z.read("models/" + model))
        z.extract("final/nl/" + base.NET, folder)
        for view in inventory["views"]:
            (member,) = [
                n
                for n in z.namelist()
                if n.startswith(f"final/sdf/{view}/") and n.endswith(".sdf")
            ]
            # As in matched-reader, align the DATE field on a temporary copy.
            # All adapted files and arcs must then match the existing inventory.
            body = re.sub(
                rb'(?m)^ \(DATE "[^"]+"\)$',
                b' (DATE "Sun Dec  6 11:48:49 2026")',
                z.read(member),
            )
            target = folder / member
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
    files, inputs, views = adapt(folder / "final", folder / "libs", folder)
    require(dict(inputs=inputs, views=views) == inventory, "delay inputs changed")
    with (folder / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-DDELAY",
                "-gspecify",
                "-ginterconnect",
                "-Tmax",
                "-s",
                "block_tb",
                "-I",
                base.LOADER.parent,
                "-o",
                folder / "chip",
                *files,
                HERE / "block.sv",
            ],
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    return {v.split("_")[1]: folder / (v + ".sdf") for v in views}


def inputs():
    for f in [
        base.LOADER,
        *(ROOT / "src" / n for n in base.RTL),
        *(ROOT / "test/models/ihp" / n for n in base.RAM),
    ]:
        require(base.digest(f.read_bytes()) == base.FREEZE["files"][f.name], f.name)
    return [
        base.digest("".join(f"{w:04x}\n" for w in words).encode()) for words in images()
    ]


def diagnostics(log, view):
    lines = log.splitlines()
    require(
        lines[-2] == "PASS" and "$finish called" in lines[-1], "incomplete simulation"
    )
    warnings = lines[:-2]
    if view is None:
        require(not warnings, "unexpected diagnostics")
    else:
        require(
            len(set(warnings)) == len(warnings) == 3044
            and all(
                s.startswith("SDF WARNING:")
                and view.name in s
                and s.endswith("TIMINGCHECK not supported.")
                for s in warnings
            ),
            "unexpected SDF diagnostics",
        )


def main():
    from argparse import ArgumentParser
    from concurrent.futures import ThreadPoolExecutor

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", choices=["rtl", "gates", "timed"], default="rtl")
    parser.add_argument(
        "--physical",
        type=Path,
        help="Buscraft-physical.zip, required for gates and timed",
    )
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument(
        "--seed", help="different sector data, one extra RTL run instead of the suite"
    )
    args = parser.parse_args()
    if args.model != "rtl" and (not args.physical or args.seed is not None):
        parser.error("use --physical for gate runs, --seed only for RTL")
    inputs()
    work = args.out.resolve()
    work.mkdir(parents=True, exist_ok=False)
    views = {}
    if args.model == "timed":
        views = compile_delayed(work, args.physical)
        wanted = set(views)
    else:
        gates = args.model == "gates"
        compile_chip(work, args.physical if gates else None)
        wanted = (
            {"functional"}
            if gates
            else {"standard", "long", "phase1", "phase2", "phase3"}
        )
    jobs = [c for c in cases() if c[0] in wanted]
    if args.seed is not None:
        jobs = [("custom", args.seed, False, 1)]

    def run_one(job):
        name, seed, extra, phase = job
        out = work / name
        prepare(out, seed, extra, phase=phase)
        cmd = ["vvp", work / "chip"]
        if name in views:
            cmd.append(f"+SDF={views[name]}")
        with (out / "run.log").open("w") as log:
            subprocess.run(
                cmd, cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True
            )
        diagnostics((out / "run.log").read_text(), views.get(name))
        raw = (out / "trace.txt").read_bytes()
        result = spi_trace(raw, list(transactions(seed, extra)))
        print(name, result, flush=True)

    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(run_one, jobs))


if __name__ == "__main__":
    main()
