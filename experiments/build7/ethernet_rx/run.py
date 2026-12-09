# SPDX-License-Identifier: Apache-2.0
"""Assemble, qualify and simulate a single set of frozen Build 7 programs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from concurrent.futures import ThreadPoolExecutor

from experiments.build7.blind import run as rig
from experiments.build7.census.bench import image
from experiments.build7.census import views
import receiver
from stimulus import Trial, batch

HERE = Path(__file__).resolve().parent
VIEWS = HERE / "views"
MANIFEST = rig.ROOT / "results/build7/census/delay-inputs.json"
META = json.loads(MANIFEST.read_text())
CORNERS = {name.split("_")[1]: name for name in META["views"]}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_model(folder, model, images):
    folder.mkdir(parents=True, exist_ok=False)
    archive = Path(os.environ["B7_PHYSICAL"])
    assert sha(archive) == rig.FREEZE["physical_zip"]
    rig.check_inputs()
    rig.extract_models(archive, folder, model != "rtl")
    commands = [f"n={len(images)};"]
    # Release the reset routes before reassigning pins across banks.
    for i in range(2):
        commands.extend(["loader_frame(0,3,14);", f"configure({i},16'h3210);"])
    for i, words in enumerate(images):
        (folder / f"{i}.hex").write_text(image(words))
        commands.extend(
            [
                f"loader_frame(0,3,{14 + i // 2});",
                f"configure({i},16'h{receiver.ROUTES[i]:04x});",
                f"upload({i},{len(words)});",
            ]
        )
    for i in reversed(range(len(images))):
        commands.extend([f"loader_frame(0,3,{14 + i // 2});", f"command({i},3,1);"])
    (folder / "setup.vh").write_text("\n".join(commands) + "\n")
    sources = [folder / n for n in rig.RAM]
    flags = ["-DFUNCTIONAL"]
    if model == "rtl":
        sources.extend(rig.ROOT / "src" / n for n in rig.RTL)
    elif model == "gates":
        sources.extend(folder / n for n in (*rig.CELLS, rig.NET))
    elif model == "timed":
        if not VIEWS.exists():
            views.extract(VIEWS)
        assert (
            sha(MANIFEST)
            == json.loads((MANIFEST.parents[1] / "hx711-sdf.json").read_text())[
                "input_manifest_sha256"
            ]
        )
        assert sha(VIEWS / "inputs.json") == sha(MANIFEST)
        sources = [
            sources[0],
            VIEWS / "sram.v",
            *[folder / n for n in rig.CELLS],
            VIEWS / "gates.v",
        ]
        for path in sources + [folder / rig.NET]:
            assert sha(path) == META["inputs"][path.name]
        flags = ["-gspecify", "-ginterconnect", "-Tmax"]
    with (folder / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                *flags,
                "-s",
                "receive_tb",
                "-I",
                rig.LOADER.parent,
                "-I",
                rig.ROOT / "src",
                "-o",
                "model.vvp",
                *sources,
                HERE / "receive_tb.sv",
            ],
            cwd=folder,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )


def simulate(out, model, images, trials, single, tie_shift=0):
    folder = out / model
    folder.mkdir()
    source = out / "models" / ("timed" if model in CORNERS else model)
    for i in range(len(images)):
        (folder / f"{i}.hex").write_bytes((source / f"{i}.hex").read_bytes())
    spacing = 64_000_000 if single else 880_000_000
    edges, specs = batch(trials, spacing, tie_shift)
    (folder / "edges.txt").write_text("".join(f"{t} {v}\n" for t, v in edges))
    rig.save(folder / "trials.json", dict(spacing=spacing, trials=specs))
    args = ["vvp", source / "model.vvp"]
    skipped = 0
    if model in CORNERS:
        name = CORNERS[model]
        sdf = VIEWS / (name + ".sdf")
        assert sha(sdf) == META["views"][name]["adapted"]
        args.append("+SDF=" + str(sdf))
        skipped = META["views"][name]["skipped_sections"]
    print("started", model, len(trials), "frames", flush=True)
    with (folder / "simulation.log").open("w") as log:
        subprocess.run(
            args, cwd=folder, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=3600
        )
    lines = (folder / "simulation.log").read_text().splitlines()
    info = [line for line in lines if not line.endswith("TIMINGCHECK not supported.")]
    assert len(lines) - len(info) == skipped, info[-8:]
    assert f"PASS active={len(images)} words={sum(map(len, images))}" in info, info[-5:]
    assert not any(
        k in line.lower() for line in info for k in ("error", "warning", "fatal", "unable")
    ), info[-5:]
    print("finished", model, flush=True)


def standard():
    return [
        Trial(101),
        Trial(202, 7300, 100, 2000, "fcs"),
        Trial(303, 12800, -100, 2000, "payload"),
        Trial(404, 15700, 0, 0, "delimiter"),
        Trial(505, 19000, 100, 2000),
        Trial(606, 5310, -100, 2000),
    ]


def run(out, models, trials, single=False):
    if not __debug__:
        raise RuntimeError("Simulation checks require assertions enabled")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    images = [receiver.sampler()] if single else receiver.images()
    print("program words", list(map(len, images)), flush=True)
    kinds = sorted({"timed" if m in CORNERS else m for m in models})
    with ThreadPoolExecutor(3) as pool:
        jobs = {
            kind: pool.submit(compile_model, out / "models" / kind, kind, images) for kind in kinds
        }

        def trial(model):
            jobs["timed" if model in CORNERS else model].result()
            simulate(out, model, images, trials, single)

        list(pool.map(trial, models))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("--single", action="store_true")
    parser.add_argument("--models", nargs="+", choices=["rtl", "gates", *CORNERS], default=["rtl"])
    args = parser.parse_args()
    run(args.folder, args.models, standard(), args.single)
