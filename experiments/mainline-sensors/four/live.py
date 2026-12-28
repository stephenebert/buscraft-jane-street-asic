# SPDX-License-Identifier: Apache-2.0
"""Rebuild the RTL and run two placements plus a separate aligned control."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(os.environ.get("BUSCRAFT_ROOT", Path(__file__).resolve().parent.parents[2])).resolve()
EXP = ROOT / "experiments/four-thermometers"
WORK = Path.cwd()
sys.path[:0] = [str(EXP), str(ROOT), str(ROOT / "experiments/wire-delay")]
from experiments.build7.blind import run as base
import aligned
import qemu
import target
import trial

if not __debug__ or WORK == EXP:
    sys.exit("Run in a separate build directory with assertions enabled.")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare():
    for item in ("guest.cpio.gz", "guest.aarch64", "kernel/.config", "kernel/fixture.ko"):
        assert digest(WORK / "stock" / item) == digest(WORK / "fixed" / item)
    assert digest(WORK / "stock/kernel/Image") != digest(WORK / "fixed/kernel/Image")
    assert digest(EXP / "key.json") == "e7bc06fe9370a61ecc7f6d2a49106beb4f642cb4b9b5fe68b0fc99c1a7059cbe"
    words = target.program()
    assert len(words) == 328 and "".join(f"{w:04x}\n" for w in words) == (EXP / "target.hex").read_text()
    if not (WORK / "target.hex").exists():
        shutil.copyfile(EXP / "target.hex", WORK / "target.hex")
    assert digest(WORK / "target.hex") == digest(EXP / "target.hex")
    ram = [ROOT / "test/models/ihp" / f for f in base.RAM]
    rtl = [ROOT / "src" / f for f in base.RTL]
    for path in [*ram, *rtl, base.LOADER]:
        assert digest(path) == base.FREEZE["files"][path.name], path
    for name in ("bench.sv", "target.hex", "target.py", "trial.py", "qemu.py", "check.py"):
        assert digest(EXP / name) == json.loads((EXP / "freeze.json").read_text())["files"][name]
    (WORK / "sim").mkdir()
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "pins_tb",
                    "-I", base.LOADER.parent, "-I", ROOT / "src", "-o", WORK / "sim/rtl.vvp",
                    *ram, *rtl, EXP / "bench.sv"], check=True)
    return json.loads((EXP / "key.json").read_text())["groups"]


def unique_launch(*args):
    cmd = launch(*args)
    lane = Path(args[1])
    cmd[2:2] = ["--name", f"bc-four-{os.getpid()}-{lane.parent.name}-{lane.name}"]
    return cmd


if __name__ == "__main__":
    groups = prepare()
    launch = qemu.launch
    qemu.launch = unique_launch
    for harness in (trial, aligned):
        harness.BIN = Path(shutil.which("vvp")).parent
        harness.D = WORK
    for label, placement, harness in (("A", 0, trial), ("B", 1, trial), ("aligned", 0, aligned)):
        for build in ("stock", "fixed"):
            case = WORK / "runs" / f"{label}-{build}"
            seals = harness.run(case, dict(model="rtl", build=build), groups[placement])
            trial.save(case / "hashes.json", seals)
            print(case.name, seals["pins.csv"], flush=True)
