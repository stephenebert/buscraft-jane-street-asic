# SPDX-License-Identifier: Apache-2.0
"""Build unchanged 50 MHz Buscraft and run the mystery cable over the pins."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path
import random
import re
import subprocess
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from firmware import images  # noqa: E402
from experiments.build7.blind import run as base  # noqa: E402

DEMO = (0x6B258F94, 0x00080000, 16, 3, 114, 13, 3000)
CONTROL = 0x76543210


def cases():
    # cable, error mask (lowest byte is answer 0), SPI count, I2C count,
    # starting byte, odd increment, stimulus phase in ps
    yield "demo", DEMO
    yield "every-byte", (*DEMO[:2], 256, 256, *DEMO[4:])
    yield "clean", (CONTROL, 0, 256, 3, 37, 159, 17301)
    # Two flips in the same response imitate a different, valid adapter.
    yield "two-errors", (CONTROL, 0x11000000, 256, 0, 0, 1, 7921)
    # Same wiring, bytes and phase. Change only which bit gets corrupted.
    yield "same-clean", (DEMO[0], 0, *DEMO[2:])
    for bit in range(32):
        yield f"same-{bit:02}", (DEMO[0], 1 << bit, *DEMO[2:])
    # Send late source selectors to one worker, then to the other.
    for name, cable in (("slow-a", 0x4B5A6978), ("slow-b", 0x69784B5A)):
        yield name, (cable, 1 << 24, 256, 2, *DEMO[4:])
    rng = random.Random(0xC4B1E)
    for bit in range(32):
        permutation = rng.sample(range(8), 8)
        cable = sum((i + 8 * rng.randrange(2)) << (4 * j) for j, i in enumerate(permutation))
        yield (
            f"flip-{bit:02}",
            (
                cable,
                1 << bit,
                16,
                2,
                rng.randrange(256),
                rng.randrange(1, 256, 2),
                1 + 625 * (bit % 32),
            ),
        )


def code():
    for path in [
        base.LOADER,
        *(ROOT / "src" / f for f in base.RTL),
        *(ROOT / "test/models/ihp" / f for f in base.RAM),
    ]:
        base.require(
            base.digest(path.read_bytes()) == base.FREEZE["files"][path.name],
            f"changed {path.name}",
        )
    return {
        name: "".join(f"{w:04x}\n" for w in words)
        for name, words in zip(("e0.hex", "e1.hex", "e2.hex", "e3.hex", "i2c.hex"), images())
    }


def delayed(folder, physical):
    """Reuse the archived qualification inputs and the existing propagation adapter."""
    from experiments.build6.bench.views import prepare

    with ZipFile(physical) as z:
        kit = z.read("build7-qualification.zip")
    base.require(
        __debug__ and base.digest(kit) == base.FREEZE["qualification_zip"],
        "expected the original chip archive, with Python assertions enabled",
    )
    inventory = json.loads((ROOT / "results/build7/census/delay-inputs.json").read_text())
    with ZipFile(io.BytesIO(kit)) as z:
        for model in (*base.CELLS, *base.RAM):
            group = "sg13cmos5l_sram" if model in base.RAM else "sg13cmos5l_stdcell"
            lib = folder / "libs" / group / "verilog"
            lib.mkdir(parents=True, exist_ok=True)
            (lib / model).write_bytes(z.read("models/" + model))
        z.extract("final/nl/" + base.NET, folder)
        for view in inventory["views"]:
            (member,) = [
                n
                for n in z.namelist()
                if n.startswith(f"final/sdf/{view}/") and n.endswith(".sdf")
            ]
            # Same normalization as the published SD-block timing fixture.
            data = re.sub(
                rb'(?m)^ \(DATE "[^"]+"\)$', b' (DATE "Sun Dec  6 11:48:49 2026")', z.read(member)
            )
            path = folder / member
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    files, inputs, views = prepare(folder / "final", folder / "libs", folder)
    base.require(dict(inputs=inputs, views=views) == inventory, "changed timing arcs")
    return files, {v.split("_")[1]: folder / (v + ".sdf") for v in views}


def compile_chip(folder, kind, physical):
    folder.mkdir()
    sdf = {}
    flags = ["-DFUNCTIONAL"]
    if kind == "sdf":
        files, sdf = delayed(folder, physical)
        flags = ["-DDELAY", "-gspecify", "-ginterconnect", "-Tmax"]
    elif kind == "gates":
        base.extract_models(physical, folder, True)
        files = [folder / k for k in (*base.RAM, *base.CELLS, base.NET)]
    else:
        files = [ROOT / "test/models/ihp" / k for k in base.RAM]
        files += [ROOT / "src" / k for k in base.RTL]
    with (folder / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                *flags,
                "-s",
                "questions_tb",
                "-I",
                base.LOADER.parent,
                "-I",
                ROOT / "src",
                "-o",
                folder / "chip",
                *files,
                HERE / "bench.sv",
            ],
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    return sdf


def run(work, label, case, program, chip, sdf=None):
    path = work / label
    path.mkdir()
    for name, body in program.items():
        (path / name).write_text(body)
    cable, errors, *options = case
    nums = [len(b.splitlines()) for b in program.values()]
    (path / "case.txt").write_text(
        " ".join(map(str, [*nums, f"{cable:08x}", f"{errors:08x}", *options])) + "\n"
    )
    cmd = ["vvp", chip]
    if sdf:
        cmd.append("+SDF=" + str(sdf))
    log = path / "run.log"
    with log.open("w") as f:
        subprocess.run(cmd, cwd=path, check=True, stdout=f, stderr=subprocess.STDOUT)
    diagnostics(log, label, sdf)
    print("captured", label, flush=True)


def diagnostics(log, label, sdf):
    lines = log.read_text().splitlines()
    base.require(len(lines) >= 2 and lines[-2] == "DONE" and "$finish called" in lines[-1], label)
    warnings = [
        x
        for x in lines[:-2]
        if not x.startswith("Probe ")
        and not (label.endswith("two-errors") and x.startswith("SPI mismatch"))
    ]
    if sdf:
        base.require(
            len(set(warnings)) == len(warnings) == 3044
            and all(
                x.startswith("SDF WARNING:")
                and sdf.name in x
                and x.endswith("TIMINGCHECK not supported.")
                for x in warnings
            ),
            f"{label} SDF diagnostics, see {log}",
        )
    else:
        base.require(not warnings, f"{label}: {warnings[:3]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--physical", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--suite", choices=("demo", "sweep", "physical"), default="demo")
    parser.add_argument("--cable", help="eight hex digits, from output 7 to output 0")
    parser.add_argument("--flip", type=int, choices=range(32), help="flip a response bit, 0..31")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("use at least one worker")
    if args.physical and args.suite != "physical":
        parser.error("use --suite physical with the physical kit")
    if args.suite == "physical" and not args.physical:
        parser.error("the physical suite requires --physical Buscraft-physical.zip")
    if args.suite != "demo" and (args.cable is not None or args.flip is not None):
        parser.error("custom wiring requires the demo suite")
    selected = dict(cases())
    if args.suite == "demo":
        if args.cable is not None or args.flip is not None:
            c = f"{DEMO[0]:08x}" if args.cable is None else args.cable
            if not re.fullmatch("[a-fA-F0-9]{8}", c) or len({int(d, 16) % 8 for d in c}) != 8:
                parser.error("each source 0..7 must occur exactly once")
            mask = 0 if args.flip is None else 1 << args.flip
            selected = {"custom": (int(c, 16), mask, 256, 4, *DEMO[4:])}
        else:
            selected = {"demo": DEMO}
    work = args.out.resolve()
    if work.exists():
        parser.error("choose a new output directory")
    program = code()
    work.mkdir(parents=True)
    sha = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in program.items()}
    base.save(work / "hashes.json", sha)
    print("Firmware words", [len(v.splitlines()) for v in program.values()], flush=True)
    jobs = []
    if args.suite == "physical":
        views = compile_chip(work / "sdf", "sdf", args.physical)
        for v in views:
            jobs.append((v + "-demo", DEMO, work / "sdf/chip", views[v]))
        compile_chip(work / "gate-build", "gates", args.physical)
        for key in ("demo", "clean", "two-errors", "flip-00", "flip-31"):
            jobs.append(("gates-" + key, selected[key], work / "gate-build/chip", None))
    compile_chip(work / "rtl-build", "rtl", None)
    for key, case in selected.items():
        jobs.append(("rtl-" + key, case, work / "rtl-build/chip", None))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = [pool.submit(run, work, k, c, program, path, sdf) for k, c, path, sdf in jobs]
        for result in pending:
            result.result()
    from verify import check_folder

    check_folder(work)


if __name__ == "__main__":
    main()
