# SPDX-License-Identifier: Apache-2.0
"""Reproduce the physical buffer repair from the original global-routing checkpoint."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
RECEIPT = json.loads((HERE/"repair.json").read_text())
STEP = "45-openroad-resizertimingpostgrt"
TOP = "tt_um_stephen_ebert_flex6"


def verify(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"unexpected file identity for {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True, help="original global routing run directory")
    parser.add_argument("--libs", type=Path, required=True, help="IHP libs.ref")
    parser.add_argument("--out", type=Path, required=True, help="new destination directory")
    args = parser.parse_args()
    original, libs, out = [p.resolve(strict=True) for p in (args.run, args.libs)] + [args.out.resolve()]
    verify(original/STEP/(TOP+".odb"), RECEIPT["checkpoint"])
    for name in ("eco.tcl", "stock.sdc"):
        verify(HERE/name, RECEIPT[name])
    out.mkdir(parents=True)
    for name in ("eco.tcl", "stock.sdc"):
        shutil.copyfile(HERE/name, out/name)
    command = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--cpus", "4",
               "-v", f"{libs}:/libs:ro", "-v", f"{original}:/input:ro", "-v", f"{out}:/work",
               "--entrypoint", "openroad", RECEIPT["image"], "-exit", "-threads", "4",
               "-no_splash", "/work/eco.tcl"]
    with (out/"repair.log").open("w") as log:
        subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)
    for name, expected in RECEIPT["outputs"].items():
        verify(out/name, expected)
    print("PASS byte-identical pre-route ODB, DEF and Verilog after buffer repair")


if __name__ == "__main__":
    main()
