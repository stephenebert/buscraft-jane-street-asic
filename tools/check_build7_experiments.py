# SPDX-License-Identifier: Apache-2.0
"""Recheck the saved experiments offline and execute the JavaScript model tests."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def check():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--skip-lab", action="store_true", help="explicitly omit the Node.js cross-check")
    args = cli.parse_args()
    if not __debug__ or sys.version_info < (3, 11):
        raise SystemExit("Run with Python 3.11 or later, without -O.")
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONNOUSERSITE="1")
    manifest = ROOT / "experiments/build7/qualification-inputs.sha256"
    entries = [line.split(None, 1) for line in manifest.read_text().splitlines()]
    if len({name for _, name in entries}) != 18:
        raise SystemExit("Unexpected qualification input list.")
    for expected, name in entries:
        if sha256((ROOT / name).read_bytes()).hexdigest() != expected:
            raise SystemExit("Frozen input changed: " + name)
    print("18 frozen qualification inputs match.", flush=True)
    jobs = [
        ("SocketCAN", "-m", "experiments.build7.socketcan.check"),
        ("Instruction and loader proofs", "test/build7_isa_proof/check.py"),
        ("Emulated Pico", "-m", "experiments.build7.rp_host.check"),
        ("Activity-based power", "-m", "experiments.build7.power.check"),
    ]
    if not args.skip_lab:
        if not shutil.which("node"):
            raise SystemExit("Node.js is required for the lab. Use --skip-lab for evidence only.")
        jobs.append(("Firmware lab", "demo/playground/verify.py"))
    for title, *command in jobs:
        print("\n" + title, flush=True)
        subprocess.run([sys.executable, "-B", *command], env=env, cwd=ROOT, check=True)
    if args.skip_lab:
        print("\nSKIPPED firmware lab by request. Four saved evidence checks passed.")
    else:
        print("\nFour saved evidence checks and the live firmware model test passed.")
    print("No RTL, gate, guest, power or formal tool was rerun by this command.")


if __name__ == "__main__":
    check()
