# SPDX-License-Identifier: Apache-2.0
"""Replay or capture a fixed CAN arbitration race with a drifting peer."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.build7.blind import run as base
from experiments.build7.can_arbitration.run import wire
from experiments.build7.socketcan.trial import HERE as SOCKETCAN, RESULTS, bindings, messages

from check import GATE_CASES, cases, compare_gates, validate

HERE = Path(__file__).resolve().parent
FIXTURE = RESULTS / "fixture"


def check_images():
    locked = json.loads((SOCKETCAN / "lock.json").read_text())["images"]
    base.require(bindings() == locked, "current assembler output differs from SocketCAN")
    setup = []
    for i, entry in enumerate(locked):
        text = (FIXTURE / f"engine{i}.hex").read_text()
        words = [int(w, 16) for w in text.split()]
        data = b"".join(w.to_bytes(2, "little") for w in words)
        base.require(len(words) == entry["words"] and base.digest(data) == entry["sha256"], "image")
        if i == 2:
            setup.append("loader_frame(0,3,4'hf);")
        setup.append(f"configure({i},16'h{entry['route']});")
        setup.append(f'upload({i},"engine{i}.hex",{len(words)});')
    base.require(setup == (FIXTURE / "setup.vh").read_text().splitlines(), "loader setup")


def model(work, physical):
    seed = wire(*messages()[0])
    retry = wire(0x555, 0x37)
    base.require(len(retry) == 43, "expected retry length")
    (work / "seed.vh").write_text(f"retry_bits=44'b{retry}1;\ncontend(0,{len(seed)},64'b{seed});\n")
    if physical:
        base.extract_models(physical, work, True)
        sources = [work / n for n in (*base.RAM, *base.CELLS, base.NET)]
    else:
        sources = [base.ROOT / "test/models/ihp" / n for n in base.RAM]
        sources.extend(base.ROOT / "src" / n for n in base.RTL)
    for path in [base.LOADER, *sources]:
        base.require(base.digest(path.read_bytes()) == base.FREEZE["files"][path.name], path.name)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-s",
            "can_tb",
            "-I",
            base.LOADER.parent,
            "-I",
            base.ROOT / "src",
            "-I",
            HERE,
            "-I",
            FIXTURE,
            "-o",
            work / "can.vvp",
            *sources,
            base.ROOT / "experiments/build7/can_transceiver/can_tb.sv",
        ],
        cwd=work,
        check=True,
    )


def capture(work, physical=None):
    work.mkdir(parents=True)
    model(work, physical)
    archive = work / "captures.zip"
    with ZipFile(archive, "x") as z:
        for case in cases():
            if physical and case.name not in GATE_CASES:
                continue
            d = work / case.name
            d.mkdir()
            for i in range(4):
                shutil.copyfile(FIXTURE / f"engine{i}.hex", d / f"engine{i}.hex")
            bits = wire(*messages()[2], bad=case.bad)
            if case.flip_stuff >= 0:
                i = case.flip_stuff
                bits = bits[:i] + str(1 - int(bits[i])) + bits[i + 1 :]
            p = subprocess.run(
                [
                    "vvp",
                    work / "can.vvp",
                    f"+PERIOD={case.period}",
                    f"+LATE={case.lag}",
                    f"+LENGTH={len(bits)}",
                    f"+FRAME={bits}",
                ],
                cwd=d,
                text=True,
                capture_output=True,
                timeout=600 if physical else 180,
            )
            log = p.stdout + p.stderr
            (d / "simulation.log").write_text(log)
            base.require(p.returncode == 0 and "PASS engines active" in log.splitlines(), log)
            for f in ["events.csv", "samples.csv"]:
                z.writestr(ZipInfo(f"{case.name}/{f}"), (d / f).read_bytes(), ZIP_DEFLATED)
            print("recorded", case.name, flush=True)
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="run Icarus in a new directory")
    parser.add_argument(
        "--physical", type=Path, help="use the physical ZIP for three functional gate checks"
    )
    args = parser.parse_args()
    if args.physical and not args.out:
        parser.error("--physical needs a new --out directory")
    check_images()
    rtl, gates = HERE / "captures.zip", HERE / "gates.zip"
    if args.out:
        archive = capture(args.out.resolve(), args.physical)
        reference = gates if args.physical else rtl
        with ZipFile(archive) as new, ZipFile(reference) as old:
            base.require(
                new.namelist() == old.namelist()
                and all(new.read(f) == old.read(f) for f in old.namelist()),
                "fresh pin histories differ from saved captures for this model",
            )
        if args.physical:
            gates = archive
        else:
            rtl = archive
        print("All fresh pin histories match the saved captures for this model byte for byte.")
    summary = validate(rtl)
    base.require(summary == (HERE / "summary.csv").read_text(), "different results")
    if args.out and not args.physical:
        (archive.parent / "summary.csv").write_text(summary)
    compare_gates(rtl, gates)
    print(
        "Three gate bus logs match RTL. Gate strobes rise 20 ns earlier at equal width and data.",
        file=sys.stderr,
    )
    print(summary, end="")
