# SPDX-License-Identifier: Apache-2.0
"""Run fresh pin-only RTL and optional functional-gate experiments."""

from hashlib import sha256
from pathlib import Path
import subprocess

from corpus import ROOT, require
import sys

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from experiments.build7.blind.run import FREEZE, RAM, CELLS, NET, RTL, LOADER, extract_models

HERE = Path(__file__).resolve().parent


def build(out, physical=None, live=False):
    out.mkdir(parents=True, exist_ok=False)
    if physical:
        extract_models(physical, out, True)
        files = [out / n for n in (*RAM, *CELLS, NET)]
    else:
        files = [ROOT / "test/models/ihp" / n for n in RAM] + [ROOT / "src" / n for n in RTL]
    for path in [*files, LOADER]:
        require(sha256(path.read_bytes()).hexdigest() == FREEZE["files"][path.name], path.name)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-s",
            "sensor_tb",
            *(["-DLIVE"] if live else []),
            "-I",
            HERE,
            "-I",
            LOADER.parent,
            "-I",
            ROOT / "src",
            "-o",
            "sensor.vvp",
            *files,
            HERE / "bench.sv",
        ],
        cwd=out,
        check=True,
    )


def run(out, trial, words, host, hint):
    folder = out / trial
    folder.mkdir()
    (folder / "program.hex").write_text("".join(f"{w:04x}\n" for w in words))
    (folder / "host.txt").write_text("".join(f"{t} {h}\n" for t, h in host[1:]))
    with (folder / "log.txt").open("w") as log:
        subprocess.run(
            ["vvp", "../sensor.vvp", f"+SIZE={len(words)}", f"+HINT={hint}"],
            check=True,
            cwd=folder,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    require(
        f"VERIFIED {len(words)} WORDS, {max(0, len(host) - 1)} HOST TRANSITIONS"
        in (folder / "log.txt").read_text(),
        trial + " incomplete",
    )
