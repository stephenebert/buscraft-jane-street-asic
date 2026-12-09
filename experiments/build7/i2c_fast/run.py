# SPDX-License-Identifier: Apache-2.0
"""Run the same black-box peripheral and public loader as the slower controller."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess

from ..i2c_controller.run import setup, rig
from .firmware import combined

CASES = {
    "combined": (0, 0, 0),
    "alternate": (0, 0, 1),
    "stretched": (0, 1, 0),
    "nack_address": (1, 0, 0),
    "nack_data": (2, 0, 0),
    "nack_restart": (3, 0, 0),
}


VARIANTS = {"fixed": (0, False), "guard": (1, False), "adaptive": (0, True)}
PHASES = range(390, 411)


def simulate(folder, case, guard=0, adaptive=False, response=403):
    work = folder / (case if response == 403 else f"phase{response}")
    work.mkdir()
    words = combined(guard, adaptive=adaptive)
    (work / "image.hex").write_text("".join(f"{w:04x}\n" for w in words))
    nack, stretch, alt = CASES[case]
    with (work / "simulation.log").open("w") as log:
        subprocess.run(
            [
                "vvp",
                folder.parent / "trial.vvp",
                f"+SIZE={len(words)}",
                f"+NACK={nack}",
                f"+STRETCH={stretch}",
                f"+ALT={alt}",
                f"+RESPONSE={response}",
            ],
            cwd=work,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=600,
        )
    rig.require(
        f"verified_words={len(words)} arms=1 engine=0" in (work / "simulation.log").read_text(),
        "image readback",
    )
    print(folder.name, case, len(words), "words", flush=True)


def run(out, physical, jobs=3):
    rig.check_inputs()
    out.mkdir(parents=True, exist_ok=False)
    for model in ("rtl", "gates"):
        folder = out / model
        setup(folder, physical, model == "gates")
        with ThreadPoolExecutor(jobs) as pool:
            for name, (guard, adaptive) in VARIANTS.items():
                root = folder / name
                root.mkdir()
                list(pool.map(lambda case: simulate(root, case, guard, adaptive), CASES))
                if model == "rtl" or adaptive:
                    list(
                        pool.map(
                            lambda ns: simulate(root, "stretched", guard, adaptive, ns),
                            (ns for ns in PHASES if ns != 403),
                        )
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--physical", type=Path, default=os.environ.get("B7_PHYSICAL"))
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if not args.physical:
        parser.error("supply --physical or set B7_PHYSICAL")
    run(args.out.resolve(), args.physical, args.jobs)
