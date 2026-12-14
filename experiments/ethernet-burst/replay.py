# SPDX-License-Identifier: Apache-2.0
"""Replay the burst schedules on the submitted Build 7 RTL and optionally gates."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

from verify import CASES, HERE, ROOT, inspect, schedule

# The historical test rig checks the hash of the original assembler. Use its
# exact source in scratch. The updated assembler generates identical images.
REV = "0412b554cc6623ad2832fab81d58c5fe47fa11fe"


def frozen_rig(work):
    paths = [
        "tools",
        "src",
        "experiments/build7/blind",
        "experiments/build7/ethernet_rx",
        "experiments/build7/census",
        "experiments/build6/bench",
        "experiments/build7/qualification-inputs.sha256",
        "experiments/build7/physical",
        "experiments/hx711_timing/loader_tasks.vh",
        "results/build7/census/delay-inputs.json",
        "results/build7/hx711-sdf.json",
        "librelane_plugin_build7.py",
        "docs/info.md",
        "experiments/build7/collect_qualification.py",
        "librelane_plugin_sram_pdn.py",
        "odb_stripes.py",
        "info.yaml",
    ]
    packet = subprocess.check_output(
        ["git", "archive", "--format=zip", REV, *paths], cwd=ROOT
    )
    source = work / "source"
    with ZipFile(io.BytesIO(packet)) as z:
        z.extractall(source)
    receiver = source / "experiments/build7/ethernet_rx"
    sys.path[:0] = [str(source), str(receiver)]
    import run

    assert run.rig.ROOT == source and run.HERE == receiver
    return run


def simulate(build, folder, case, expected):
    folder.mkdir(parents=True)
    for i in range(4):
        shutil.copy(build / f"{i}.hex", folder)
    _, edges = schedule(case)
    (folder / "edges.txt").write_text("".join(f"{t} {v}\n" for t, v in edges))
    with (folder / "log").open("w") as log:
        subprocess.run(
            ["vvp", build / "model.vvp"],
            cwd=folder,
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=3600,
        )
    lines = (folder / "log").read_text().splitlines()
    assert "PASS active=4 words=1226" in lines
    assert not any(
        w in line.lower() for line in lines for w in ("error", "fatal", "warning")
    )
    actual = inspect(case, (folder / "pins.csv").read_bytes())
    assert actual == expected["cases"][case], case
    if build.name == "gates":
        assert actual["pins_sha256"] == expected["gates_sha256"][case]
    print(build.name, case, "matched", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", required=True, type=Path, help="fresh scratch directory"
    )
    parser.add_argument(
        "--physical", required=True, type=Path, help="Buscraft-physical.zip"
    )
    parser.add_argument(
        "--gates", action="store_true", help="also run functional gates"
    )
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    work = args.out.resolve()
    work.mkdir(parents=True)
    os.environ["B7_PHYSICAL"] = str(args.physical.resolve())
    os.environ["TMPDIR"] = str(work)
    run = frozen_rig(work)
    expected = json.loads((HERE / "results.json").read_text())
    assert REV == expected["source"]
    for model in ["rtl", "gates"] if args.gates else ["rtl"]:
        build = work / "models" / model
        run.compile_model(build, model, run.receiver.images())
        for i in range(4):
            data = (build / f"{i}.hex").read_bytes()
            assert sha256(data).hexdigest() == expected["programs_sha256"][i]
        with ThreadPoolExecutor(args.jobs) as pool:
            jobs = [
                pool.submit(simulate, build, work / model / c, c, expected)
                for c in CASES
            ]
            for job in jobs:
                job.result()


if __name__ == "__main__":
    main()
