# SPDX-License-Identifier: Apache-2.0
"""Decode the pilot recordings or repeat the three delay simulations."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

from run import HERE, LOADER, ROOT, BOUNDARY, assemble, require, score, test
from check import DATA, decode, frames
from experiments.build6.bench.views import prepare  # noqa: E402

INVENTORY = ROOT / "results/build7/census/delay-inputs.json"
MODELS = json.loads(INVENTORY.read_bytes())
VIEWS = MODELS["views"]
ORIGINAL = "nom_slow_1p08V_125C"


def jobs():
    yield "base", ORIGINAL, BOUNDARY[:16]
    for view in VIEWS:
        yield "candidate", view, BOUNDARY


def compile_views(out, physical):
    # Restore only the DATE field. Every adapted model has a registered digest.
    packet = out / "build7-qualification.zip"
    with ZipFile(physical) as kit:
        packet.write_bytes(kit.read(packet.name))
    registered = ROOT / "experiments/build7/blind/freeze.json"
    require(sha256(packet.read_bytes()).hexdigest() == json.loads(registered.read_bytes())["qualification_zip"],
            "wrong qualification archive")
    with ZipFile(packet) as z:
        for name in MODELS["inputs"]:
            if name.startswith("sg13") or name.startswith("RM_"):
                lib = "sg13cmos5l_sram" if name.startswith("RM_") else "sg13cmos5l_stdcell"
                path = out / "libs" / lib / "verilog" / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(z.read("models/" + name))
            elif name.endswith(".nl.v"):
                z.extract("final/nl/" + name, out)
        for view in VIEWS:
            member, = [n for n in z.namelist() if n.startswith(f"final/sdf/{view}/") and n.endswith(".sdf")]
            path = out / member
            path.parent.mkdir(parents=True)
            path.write_bytes(re.sub(rb'(?m)^ \(DATE "[^"]+"\)$', b' (DATE "Sun Dec  6 11:48:49 2026")',
                                    z.read(member)))
    files, inputs, views = prepare(out / "final", out / "libs", out)
    require(dict(inputs=inputs, views=views) == MODELS, "different timing inputs")
    with (out / "compile.log").open("w") as log:
        subprocess.run(["iverilog", "-g2012", "-DDELAY", "-gspecify", "-ginterconnect", "-Tmax",
                        "-s", "timing", "-I", LOADER, "-o", out / "timing", *files, HERE / "timing.sv"],
                       stdout=log, stderr=subprocess.STDOUT, check=True)


def diagnostics(lines, view, size):
    require(len(lines) == VIEWS[view]["skipped_sections"] + 2 and len(set(lines)) == len(lines)
            and all(line.startswith("SDF WARNING:") and f"/{view}.sdf:" in line
                    and line.endswith("TIMINGCHECK not supported.") for line in lines[:-2])
            and lines[-2] == f"Done {size} frames" and "$finish called" in lines[-1],
            "unexpected simulator diagnostic")


def simulate(out, job):
    image, view, grid = job
    test(out, image, view, grid, out / (view + ".sdf"))
    prefix = out / f"{image}-{view}"
    diagnostics(prefix.with_suffix(".log").read_text().splitlines(), view, len(grid))
    return prefix.with_suffix(".pins").read_bytes()


def check(out=None, physical=None, workers=2):
    record = json.loads((HERE / "delays.json").read_text())
    if out:
        out.mkdir(parents=True, exist_ok=False)
        compile_views(out, physical)
        for image in ("base", "candidate"):
            (out / (image + ".hex")).write_bytes(assemble(image == "candidate"))
        with ThreadPoolExecutor(workers) as pool:
            fresh = list(pool.map(lambda j: simulate(out, j), jobs()))
    with ZipFile(HERE / "delays.zip") as z:
        for i, (image, view, grid) in enumerate(jobs()):
            name = f"{image}-{view}"
            raw = z.read(name + ".pins")
            diagnostics(z.read(name + ".log").decode().splitlines(), view, len(grid))
            if out:
                require(fresh[i] == raw, "different pin events")
            result = score(raw, grid)
            require(record[name] == dict(pins=sha256(raw).hexdigest(), sdf=VIEWS[view]["adapted"],
                                         image=sha256(assemble(image == "candidate")).hexdigest(),
                                         results=result), "changed recording or firmware")
            if image == "base":
                with ZipFile(DATA / "prior-captures.zip") as prior:
                    old = json.loads(prior.read(view + "/checked.json"))["rows"]
                rows = [r for r in old if r["half_ps"] == 190_000]
                for k, params, events in frames(raw, [(*r, 0) for r in grid], "20"):
                    bits, setup, hold = decode(events, *params[:3])
                    r = rows[k]
                    require((bits, min(setup), min(hold)) ==
                            (r["bits"], r["min_setup_ps"], r["min_hold_ps"]), "control changed")
            print(name, result)
    print("PASS  Delayed SPI pilot, 16 control and 96 candidate replies.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    require(bool(args.physical) == bool(args.out), "supply both --out and --physical")
    check(args.out.resolve() if args.out else None, args.physical, args.jobs)
