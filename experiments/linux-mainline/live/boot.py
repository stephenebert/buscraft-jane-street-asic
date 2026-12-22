# SPDX-License-Identifier: Apache-2.0
"""Boot a mainline Linux guest against the matrix RTL bench and check one run."""
import argparse
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MATRIX = ROOT / "evidence/linux-evidence.zip"
PACK = HERE.parent / "adapter/recordings.zip"
sys.path[:0] = [str(ROOT), str(HERE.parents[1] / "twelve-drivers/linux")]
from experiments.build7.blind.run import FREEZE, LOADER, RAM, RTL, digest, require
import guest

require(digest(MATRIX.read_bytes()) == "43b5829163ee07284eea4e6055d918c7f51d757035ca763f080c3435a0821b18",
        "original matrix archive")
sys.path.insert(0, str(MATRIX / "linux-evidence/matrix"))
import run  # Original matrix runner and firmware. guest above supplies the mainline launcher.


def compile_rtl(folder):
    folder.mkdir()
    bench = folder / "pins_tb.sv"
    with ZipFile(MATRIX) as z:
        bench.write_bytes(z.read("linux-evidence/matrix/pins_tb.sv"))
    files = [ROOT / "test/models/ihp" / name for name in RAM]
    files.extend(ROOT / "src" / name for name in RTL)
    for path in [*files, LOADER]:
        require(digest(path.read_bytes()) == FREEZE["files"][path.name], path.name)
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "pins_tb",
                    "-I", LOADER.parent, "-I", ROOT / "src", "-o", "trial.vvp",
                    *files, bench], cwd=folder, check=True)


def readings(log):
    return [line.split(b" ms=")[0] for line in log.splitlines() if line.startswith(b"MATRIX_")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("guest_dir", type=Path, help="output of build.sh")
    parser.add_argument("out", type=Path, help="new directory for this one run")
    parser.add_argument("--driver", choices=sorted(set(run.DRIVERS) - {"ds620"}), default="ds1621")
    parser.add_argument("--errno", type=int, choices=(6, 121), default=6)
    args = parser.parse_args()
    work, out = args.guest_dir.resolve(), args.out.resolve()
    for name in ("kernel/Image", "guest.cpio.gz"):
        if not (work / name).is_file():
            parser.error(f"missing {work / name}")
    control = (work / "kernel/control-source.sha256").is_file()
    if (control or args.errno == 6) and args.driver not in {
        "ds1621", "lm77", "lm63", "adm1025", "lm95241", "ad7414"
    }:
        parser.error("this driver has a recording only for stock with --errno 121")
    group = "control" if control else "matrix"
    case = f"{group}/rtl/{args.driver}-{args.errno}"
    out.mkdir()
    compile_rtl(out / "rtl")
    # Mount the build read-only. Only the new case directory is writable in QEMU.
    run.interactive = lambda _, *params: guest.interactive(work, *params)
    run.trial(out, group, "rtl", args.driver, args.errno)

    require(digest(PACK.read_bytes()) == "47a6ce38088ea4c309e01be403a1d0e7f1ed127dfbfbf162fc23248dd10da638",
            "mainline archive")
    with ZipFile(PACK) as z:
        for name in ("target.hex", "watch.hex", "pins.csv", "exchanges.jsonl"):
            require((out / case / name).read_bytes() == z.read(f"{case}/{name}"), name)
        log = (out / case / "linux-console.log").read_bytes()
        require(b"Linux version 7.4.0 " in log, "kernel version")
        require(readings(log) == readings(z.read(f"{case}/linux-console.log")), "guest results")
    print(f"PASS  Firmware, pins, transfers and Linux readings match {case}.")


if __name__ == "__main__":
    main()
