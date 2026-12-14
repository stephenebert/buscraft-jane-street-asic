# SPDX-License-Identifier: Apache-2.0
"""Check the saved five-SRAM readback or repeat it with Icarus."""

import argparse
import gzip
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments.build7.blind import run as base
from experiments.build7.blind.run import require

HERE = Path(__file__).resolve().parent


def simulate(work):
    work.mkdir(parents=True)
    models = [base.ROOT / "test/models/ihp" / f for f in base.RAM]
    models += [base.ROOT / "src" / f for f in base.RTL]
    for path in [base.LOADER, *models]:
        require(
            base.digest(path.read_bytes()) == base.FREEZE["files"][path.name],
            f"changed {path.name}",
        )
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-s",
            "patterns_tb",
            "-I",
            base.LOADER.parent,
            "-o",
            "patterns.vvp",
            *models,
            HERE / "patterns_tb.sv",
        ],
        cwd=work,
        check=True,
    )
    subprocess.run(["vvp", "patterns.vvp"], cwd=work, timeout=180, check=True)
    return (work / "readback.txt").read_bytes()


def check(raw):
    observed = {}
    for line in raw.decode("ascii").splitlines():
        phase, bank, address, word = line.split()
        key = int(phase), int(bank), int(address)
        require(key not in observed, f"duplicate {key}")
        observed[key] = int(word, 16)
    # Generate expected words by repeatedly adding an odd step modulo 65536.
    expected = {}
    value = 0
    for bank in range(5):
        for addr in range(512):
            value = (value + 0x9E37) & 0xFFFF
            expected[0, bank, addr] = value
            expected[1, bank, addr] = 0xFFFF - value
    controls = {
        (2, 3, 511): expected[1, 3, 511] ^ 0x8000,
        (2, 4, 255): expected[1, 4, 256],
        (2, 4, 256): expected[1, 4, 255],
    }
    for _, bank, addr in controls:
        expected[2, bank, addr] = expected[1, bank, addr]
    require(observed.keys() == expected.keys(), "incomplete readback or extra address")
    changed = {key: word for key, word in observed.items() if word != expected[key]}
    require(changed == controls, f"unexpected mismatch set {list(changed)[:8]}")
    print("PASS 4096 private + 1024 shared word comparisons, both polarities")
    for key, word in changed.items():
        _, bank, addr = key
        print(
            f"Detected control in bank {bank} at {addr}: {expected[key]:04x} -> {word:04x}"
        )
    print("readback.txt SHA-256", base.digest(raw))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="repeat RTL run in a new directory")
    args = parser.parse_args()
    saved = gzip.decompress((HERE / "readback.txt.gz").read_bytes())
    data = simulate(args.out.resolve()) if args.out else saved
    check(data)
    require(data == saved, "fresh readback differs from recording")
