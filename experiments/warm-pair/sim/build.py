"""Compile the public pin bench on frozen Build 7 RTL and routed delay views."""

import json
import os
from pathlib import Path
import subprocess

if __package__:
    from . import run
else:
    import run

HERE = run.HERE
ROOT = run.ROOT
REPO = run.REPO
TIMING = REPO / "results/build7/census/delay-inputs.json"
FREEZE = REPO / "experiments/build7/blind/freeze.json"
QUAL = REPO / "experiments/build7/qualification-inputs.sha256"
LOADER = REPO / "experiments/hx711_timing/loader_tasks.vh"
RTL = ["flex_core.v", "flex_loader.v", "shared_sram.v", "flex_top_6.v"]
RAM = ["RM_IHPSG13_1P_core_behavioral_bm_bist.v", "RM_IHPSG13_1P_512x16_c2_bm_bist.v"]
DELAY = [RAM[0], "sram.v", "sg13cmos5l_udp.v", "sg13cmos5l_stdcell.v", "gates.v"]


def verify(path, expected):
    if run.digest(path) != expected:
        raise ValueError(f"Changed Build 7 input: {path}")


def inputs(work):
    verify(FREEZE, "3ce45bc5957b7fa34041af3024aaa5d3676ba73af16cc9b0532c73d16c38eda7")
    verify(QUAL, "4f889cc5b26b8362e62c7ed6aa70a16dfd3147fb2e3f18528627b6d6b5f1d02c")
    for entry in QUAL.read_text().splitlines():
        h, path = entry.split(None, 1)
        verify(REPO / path, h)
    static = json.loads(FREEZE.read_text())["files"]
    if not os.environ.get("BUSCRAFT_TIMING_KIT"):
        raise ValueError("Set BUSCRAFT_TIMING_KIT to the Build 7 timing input directory")
    cache = Path(os.environ["BUSCRAFT_TIMING_KIT"]).resolve()
    verify(TIMING, "3f2d5d47ab6484e818f552b3b9413f34670eeb3b65924d410466329008243481")
    timing = json.loads(TIMING.read_text())
    for name, h in timing["inputs"].items():
        verify(cache / name, h)
    sources = {name: (REPO / "src" / name, static[name]) for name in RTL}
    sources[LOADER.name] = (LOADER, static[LOADER.name])
    for name in RAM:
        sources[name] = (REPO / "test/models/ihp" / name, static[name])
    for name in DELAY[1:]:
        sources[name] = (cache / name, timing["inputs"][name])
    for name in run.VIEWS.values():
        sources[name + ".sdf"] = (cache / (name + ".sdf"), timing["views"][name]["adapted"])
    for name, (src, expected) in sources.items():
        if src.resolve() != (work / name).resolve():
            (work / name).write_bytes(src.read_bytes())
        verify(work / name, expected)
    return {name: h for name, (_, h) in sources.items()}


def build(bench=ROOT / "bench.sv", work=HERE):
    work = work.resolve()
    bench = bench.resolve()
    work.mkdir(exist_ok=True)
    meta = work / "build.json"
    meta.unlink(missing_ok=True)
    hashes = inputs(work)
    hashes["bench.sv"] = run.digest(bench)
    guarded = work / "guarded.sv"
    guarded.write_text(run.wire_delay.instrument(bench.read_text()))
    mode = run.calibrate()
    print("Calibration", mode, flush=True)
    commands = {}
    for kind, flags, models, top in [
        ("rtl", ["-DFUNCTIONAL"], RAM + RTL, bench),
        ("timed", ["-DTIMED", "-gspecify", "-ginterconnect", "-Tmax"], DELAY, guarded),
    ]:
        cmd = [
            run.IVERILOG,
            "-g2012",
            *flags,
            "-s",
            "pins_tb",
            "-I",
            str(work),
            "-I",
            str(bench.parent),
            "-o",
            str(work / (kind + ".vvp")),
            *[str(work / name) for name in models],
            str(top),
        ]
        commands[kind] = cmd
        log = work / (kind + ".log")
        with log.open("w") as f:
            result = subprocess.run(
                cmd,
                cwd=work,
                stdout=f,
                stderr=subprocess.STDOUT,
                env={**os.environ, "TMPDIR": str(work)},
            )
        if result.returncode:
            raise RuntimeError(f"See {log}\n{log.read_text()[-1800:]}")
        print("Built", kind, flush=True)
    verify(bench, hashes["bench.sv"])
    helpers = {
        n: run.digest(run.SUPPORT / n)
        for n in ("wire_delay.py", "wire_guard.vh", "probe.sv", "probe.sdf")
    }
    helpers[TIMING.name] = run.digest(TIMING)
    for name in ("build.py", "run.py"):
        helpers[name] = run.digest(HERE / name)
    built = ["rtl.vvp", "timed.vvp", "guarded.sv", *(s + ".sdf" for s in run.VIEWS.values())]
    record = dict(
        calibration=mode,
        commands=commands,
        inputs=hashes,
        helpers=helpers,
        outputs={n: run.digest(work / n) for n in built},
    )
    meta.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    return record


if __name__ == "__main__":
    build()
