# SPDX-License-Identifier: Apache-2.0
"""Replay the Ethernet checker on the slow routed Build 7 model."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from verify_stream import HERE, ROOT, schedule, select_cases
from replay import REV, frozen_rig

sys.path.insert(0, str(ROOT / "experiments/wire-delay"))
import wire_delay as wire
from check import prepare_models

VIEW = "nom_slow_1p08V_125C"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def build_model(work, physical):
    os.environ["B7_PHYSICAL"] = str(physical)
    run = frozen_rig(work)
    import firmware

    ref = json.loads((HERE / "results.json").read_text())
    assert REV == ref["rig_commit"]
    assert digest(HERE / "firmware.py") == ref["firmware_sha256"]
    run.receiver.ROUTES = firmware.ROUTES
    programs = firmware.images()
    assert list(map(len, programs)) == ref["words"]
    # Reuse the frozen loader sequence and its checks on the physical inputs.
    model = work / "model"
    run.compile_model(model, "rtl", programs)
    assert [digest(model / f"{i}.hex") for i in range(4)] == ref["programs_sha256"]
    sources, views = prepare_models(physical, model)
    spec = views[VIEW]
    bench = run.HERE / "receive_tb.sv"
    guarded = model / "guarded.sv"
    guarded.write_text(wire.instrument(bench.read_text()))
    shutil.copyfile(run.rig.LOADER, model / "loader_tasks.vh")
    cmd = [
        "iverilog",
        "-g2012",
        "-DTIMED",
        "-gspecify",
        "-ginterconnect",
        "-Tmax",
        "-s",
        "receive_tb",
        "-I",
        ".",
        "-o",
        "slow.vvp",
        *(str(p.relative_to(model)) for p in sources),
        guarded.name,
    ]
    log = model / "slow.log"
    with log.open("xb") as out:
        subprocess.run(cmd, cwd=model, check=True, stdout=out, stderr=subprocess.STDOUT)
    diagnostics = log.read_text().splitlines()
    assert all(": warning: Timing checks are not supported." in s for s in diagnostics)
    info = dict(
        view=VIEW,
        spec=spec,
        mode=wire.calibrate(),
        command=cmd,
        physical_sha256=digest(physical),
        rig_commit=REV,
        bench_sha256=digest(bench),
        guarded_sha256=digest(guarded),
        setup_sha256=digest(model / "setup.vh"),
        programs_sha256=ref["programs_sha256"],
        compiler_warnings=len(diagnostics),
        simulator=subprocess.check_output(
            ["vvp", "-V"], stderr=subprocess.STDOUT, text=True
        ).splitlines()[0],
    )
    (work / "build.json").write_text(json.dumps(info, indent=2) + "\n")
    print(VIEW, info["mode"], ref["words"], flush=True)
    return model, spec


def simulate(model, spec, case):
    out = model.parent / case
    out.mkdir()
    for i in range(4):
        shutil.copyfile(model / f"{i}.hex", out / f"{i}.hex")
    frames, edges = schedule(case)
    (out / "edges.txt").write_text("".join(f"{t} {v}\n" for t, v in edges))
    print(f"Starting {case}, {len(frames)} frames", flush=True)
    sdf = model / (VIEW + ".sdf")
    assert digest(sdf) == spec["adapted"]
    with wire.verified_sdf(sdf) as view, (out / "log").open("xb") as log:
        subprocess.run(
            ["vvp", "-i", model / "slow.vvp", *view.plusargs],
            cwd=out,
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        (proof,) = [
            a.split("=", 1)[1] for a in view.guard_args if a.startswith("+WIRE_PROOF=")
        ]
        shutil.copyfile(proof, out / "clock.txt")
    lines = (out / "log").read_text().splitlines()
    warnings = lines[:-2]
    assert len(set(warnings)) == len(warnings) == spec["skipped_sections"]
    assert all(
        s.startswith("SDF WARNING:") and s.endswith("TIMINGCHECK not supported.")
        for s in warnings
    )
    assert lines[-2] == "PASS active=4 words=1062" and "$finish called" in lines[-1]
    assert (out / "clock.txt").read_text() == "223 194\n"
    print(f"Captured {case} {digest(out / 'pins.csv')}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--case", action="append")
    parser.add_argument("--long", action="store_true", help="include random256")
    args = parser.parse_args()
    cases = select_cases(args.case, args.long)
    work = args.out.resolve()
    work.mkdir(parents=True)
    os.environ["TMPDIR"] = str(work)
    model, spec = build_model(work, args.physical.resolve())
    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(lambda name: simulate(model, spec, name), cases))


if __name__ == "__main__":
    main()
