# SPDX-License-Identifier: Apache-2.0
"""Check saved pin histories or resimulate the fixed digital PD exchange."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.build7.blind import run as base
from experiments.build7.census.bench import image
from check import CASES, check_timing, inspect, stimulus
from firmware import build

HERE = Path(__file__).resolve().parent
ROOT = base.ROOT


def model(work):
    sources = [ROOT / "test/models/ihp" / name for name in base.RAM]
    sources.extend(ROOT / "src" / name for name in base.RTL)
    for path in [base.LOADER, *sources]:
        base.require(
            base.digest(path.read_bytes()) == base.FREEZE["files"][path.name],
            f"changed {path.name}",
        )
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-s",
            "pins_tb",
            "-I",
            base.LOADER.parent,
            "-I",
            ROOT / "src",
            "-o",
            work / "pins.vvp",
            *sources,
            base.HERE / "pins_tb.sv",
        ],
        cwd=work,
        check=True,
    )


def simulate(work, words, case):
    run = work / case
    run.mkdir()
    events = stimulus(case)
    (run / "image.hex").write_text(image(words))
    (run / "host.txt").write_text(base.stimulus_text(events))
    result = subprocess.run(
        ["vvp", work / "pins.vvp", f"+SIZE={len(words)}"],
        cwd=run,
        capture_output=True,
        text=True,
        timeout=240,
    )
    report = result.stdout + result.stderr
    (run / "simulation.log").write_text(report)
    status = f"verified_words={len(words)} arms=1 engine=0"
    base.require(result.returncode == 0 and status in report.splitlines(), report)
    base.capture(run / "pins.csv", events)
    return (run / "pins.csv").read_bytes(), status


def record(work, words):
    work.mkdir(parents=True)
    model(work)
    archive = work / "captures.zip"
    with ThreadPoolExecutor(3) as pool, zipfile.ZipFile(archive, "x") as z:
        jobs = {case: pool.submit(simulate, work, words, case) for case in CASES}

        def save(name, data):
            z.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)

        save("image.hex", image(words))
        for case, job in jobs.items():
            pins, status = job.result()
            save(f"{case}/pins.csv", pins)
            save(f"{case}/loader.txt", status + "\n")
    return archive


def verify(archive, words, decoder):
    frames = {}
    with zipfile.ZipFile(archive) as z:
        base.require(z.read("image.hex") == image(words).encode(), "firmware changed")
        print(
            f"{len(words)} words, image.hex SHA-256 {base.digest(z.read('image.hex'))}"
        )
        root = zipfile.Path(z)
        for case in CASES:
            path = root / case
            base.require(
                (path / "loader.txt").read_text()
                == f"verified_words={len(words)} arms=1 engine=0\n",
                "loader",
            )
            rows = base.capture(path / "pins.csv", stimulus(case))
            frames[case] = inspect(case, rows)
            if decoder:
                from sigrok_check import cross_check

                cross_check(decoder, rows, frames[case])
    check_timing(frames)
    if decoder:
        print("Pinned sigrok decoder confirmed all packet fields and CRC outcomes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="run Icarus in a new directory")
    parser.add_argument(
        "--decoder", type=Path, help="optional local USB PD decoder pd.py"
    )
    args = parser.parse_args()
    saved = HERE / "captures.zip"
    words = build()
    target = record(args.out.resolve(), words) if args.out else saved
    verify(target, words, args.decoder)
    if target != saved:
        with zipfile.ZipFile(target) as new, zipfile.ZipFile(saved) as ref:
            base.require(
                new.namelist() == ref.namelist()
                and all(new.read(n) == ref.read(n) for n in new.namelist()),
                "new recording differs from saved data",
            )
            print("All fresh captures match the saved files byte for byte.")
