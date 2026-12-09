# SPDX-License-Identifier: Apache-2.0
"""Run pairs of fresh three-bus sessions on RTL or prepared timing views."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

from examples.build6.advanced.timing.schedule import SHIFTS, streams, events
from examples.sram512.assemble import IMAGES
from tools.hardware_profile import profile
from tools.sram_simulation import sram_models

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
CORNERS = dict(fast="nom_fast_1p32V_m40C", typ="nom_typ_1p20V_25C", slow="nom_slow_1p08V_125C")
HEADER = ROOT / "experiments/hx711_timing/loader_tasks.vh"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def compile_model(out, timing):
    if timing:
        lib = timing / "libs.ref"
        cells = lib / "sg13cmos5l_stdcell/verilog"
        src = [lib / "sg13cmos5l_sram/verilog/RM_IHPSG13_1P_core_behavioral_bm_bist.v",
               timing / "views/sram.v", cells / "sg13cmos5l_udp.v",
               cells / "sg13cmos5l_stdcell.v", timing / "views/gates.v"]
        flags = ["-gspecify", "-ginterconnect", "-Tmax"]
    else:
        src = sram_models(ROOT) + [ROOT / p for p in profile("flex-quad-512")["rtl_sources"]]
        flags = ["-DFUNCTIONAL"]
    src.append(HERE / "timed_buses_tb.sv")
    cmd = ["iverilog", "-g2012", "-s", "timed_buses_tb", "-I", HEADER.parent,
           *flags, "-o", out / "buses.vvp", *src]
    with (out / "compile.log").open("w") as log:
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True)
    save(out / "inputs.json", dict(sources={p.name: digest(p) for p in src + [HEADER, HERE/"schedule.py"]},
                                   flags=flags, simulation=digest(out/"buses.vvp")))


def images(out):
    hashes = {}
    for name, assemble, size, expected in IMAGES:
        if name not in {"can-sampler.hex", "can-crc.hex", "smbus.hex", "lin.hex"}:
            continue
        words = assemble().words
        data = "".join(f"{word:04x}\n" for word in words)
        (out / name).write_text(data)
        if len(words) != size or digest(out / name) != expected:
            raise ValueError(f"firmware mismatch for {name}")
        hashes[name] = expected
    if len(hashes) != 4:
        raise ValueError("missing firmware")
    return hashes


def run_batch(model, dest, name, batch, timing, programs, base):
    out = dest / name / f"batch{batch}"
    out.mkdir(parents=True)
    for file in programs:
        shutil.copyfile(model / file, out / file)
    names = list(SHIFTS)[batch*2:batch*2+2]
    captures = {}
    for index, key in enumerate(names):
        case = out / f"case{index}"
        case.mkdir()
        text = "".join(f"{t} {v:02x}\n" for t, v in events(base, key))
        (case / "stimulus.txt").write_text(text)
        captures[key] = dict(offsets_ps=SHIFTS[key], stimulus=digest(case/"stimulus.txt"))
    cmd = ["vvp", model/"buses.vvp", "+COUNT=2"]
    sdf = None
    if name in CORNERS:
        sdf = timing / "views" / (CORNERS[name]+".sdf")
        cmd.append("+SDF="+str(sdf))
    spec = dict(view=name, batch=batch, images=programs, captures=captures,
                delay_file=digest(sdf) if sdf else None, model=digest(model/"buses.vvp"))
    save(out/"plan.json", spec)
    print(time.ctime(), "start", name, names, flush=True)
    start = time.monotonic()
    with (out/"run.log").open("w") as log:
        result = subprocess.run(cmd, cwd=out, stdout=log, stderr=subprocess.STDOUT)
    lines = (out/"run.log").read_text().splitlines()
    warnings = [s for s in lines if s.startswith("SDF WARNING:") and s.endswith("TIMINGCHECK not supported.")]
    if result.returncode or len(warnings) != (3072 if sdf else 0) or "COMPLETE 2" not in lines:
        raise ValueError(f"incomplete {out} {lines[-3:]}")
    if len([s for s in lines if s.startswith("PASS engines active ")]) != 2:
        raise ValueError("engine state missing")
    for index, key in enumerate(names):
        spec["captures"][key]["events"] = digest(out/f"case{index}/events.csv")
    spec.update(elapsed_s=round(time.monotonic()-start, 3), log=digest(out/"run.log"),
                unsupported=len(warnings))
    save(out/"receipt.json", spec)
    print(time.ctime(), "done", name, names, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timing", type=Path, help="prepared libs.ref and views directory")
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    out = args.out.resolve()
    timing = args.timing.resolve() if args.timing else None
    model = out / ("gates-model" if timing else "rtl-model")
    model.mkdir(parents=True)
    base = streams()
    programs = images(model)
    compile_model(model, timing)
    views = [*CORNERS, "control"] if timing else ["rtl"]
    with ThreadPoolExecutor(args.jobs) as pool:
        tasks = [pool.submit(run_batch, model, out, name, batch, timing, programs, base)
                 for batch in range(3) for name in views]
        for task in tasks:
            task.result()


if __name__ == "__main__":
    main()
