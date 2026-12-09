# SPDX-License-Identifier: Apache-2.0
"""Replay a public-pad transaction with the three previously audited delay views."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import json
import subprocess
from .bench import base, image
from .pxx1 import firmware, judge
from .pxx1.run import feed
from . import run, receiver


def compile_timed(views, root):
    root.mkdir(parents=True, exist_ok=False)
    base.check_inputs()
    archive = Path(os.environ["B7_PHYSICAL"])
    base.require(
        base.digest(archive.read_bytes()) == base.FREEZE["physical_zip"], "physical archive"
    )
    base.extract_models(archive, root, True)
    meta = json.loads((base.ROOT / "results/build7/hx711-sdf.json").read_text())
    inputs = views / "inputs.json"
    base.require(
        base.digest(inputs.read_bytes()) == meta["input_manifest_sha256"], "delay manifest"
    )
    manifest = json.loads(inputs.read_text())
    sources = [
        root / base.RAM[0],
        views / "sram.v",
        *[root / x for x in base.CELLS],
        views / "gates.v",
    ]
    for p in sources + [root / base.NET]:
        base.require(base.digest(p.read_bytes()) == manifest["inputs"][p.name], p.name)
    tb = (base.HERE / "pins_tb.sv").read_text()
    tb = (
        tb.replace(
            "    reg clk",
            """    string sdf_path;
    initial begin
        if (!$value$plusargs("SDF=%s",sdf_path)) $fatal(1,"missing SDF");
        $sdf_annotate(sdf_path,dut);
    end
    reg clk""",
        )
        .replace("($time-origin)/1000,host", "($time-origin),host")
        .replace('"ns,host', '"ps,host')
    )
    (root / "timed.sv").write_text(tb)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-gspecify",
            "-ginterconnect",
            "-Tmax",
            "-s",
            "pins_tb",
            "-I",
            base.LOADER.parent,
            "-o",
            root / "timed.vvp",
            *sources,
            root / "timed.sv",
        ],
        check=True,
    )
    return manifest["views"]


def simulate(root, views, corner, meta, role, key):
    sdf = views / (corner + ".sdf")
    base.require(base.digest(sdf.read_bytes()) == meta["adapted"], "SDF digest")
    folder = root / role / corner
    folder.mkdir(parents=True)
    if role == "pxx1":
        payload = judge.cases()["upper"]
        words = firmware.assemble()
        peer = feed(payload, 4_500_000)
    else:
        fw, values, words = run.parameters(role, key)
        peer = run.stimulus(0, fw.END_NS)
    text = image(words)
    (folder / "image.hex").write_text(text)
    (folder / "host.txt").write_text(base.stimulus_text(peer))
    with (folder / "log").open("w") as stream:
        subprocess.run(
            ["vvp", root / "timed.vvp", "+SDF=" + str(sdf), f"+SIZE={len(words)}"],
            cwd=folder,
            check=True,
            stderr=subprocess.STDOUT,
            stdout=stream,
            timeout=1800,
        )
    log = (folder / "log").read_text()
    warn = [
        l
        for l in log.splitlines()
        if any(w in l.lower() for w in ["warning", "error", "fatal", "unable to"])
    ]
    base.require(f"verified_words={len(words)} arms=1 engine=0" in log, "loader")
    base.require(
        len(warn) == meta["skipped_sections"]
        and all(l.endswith("TIMINGCHECK not supported.") for l in warn),
        "SDF diagnostics",
    )
    rows = receiver.read_ps(folder / "pins.csv")
    base.require(rows[-1][0] == peer[-1][0] * 1000 + 2, "end time")
    base.require(all(not (d & o) and not ((h ^ v) & ~o) for t, h, d, v, o in rows), "pin ownership")
    rec = dict(
        role=role,
        corner=corner,
        image=base.digest(text.encode()),
        sdf=meta["adapted"],
        pins_sha256=base.digest((folder / "pins.csv").read_bytes()),
        rows=len(rows),
        timingcheck_unsupported=len(warn),
        time_unit="ps",
    )
    metrics, ann = receiver.analyze(role, rows, key)
    rec.update(metrics)
    if ann is not None:
        base.save(folder / "decoded.json", ann)
    base.save(folder / "result.json", rec)
    print(role, corner, "recorded", len(rows), "rows", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--views", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--key", type=Path, default=run.draw.HERE / "test-key.hex")
    p.add_argument("roles", nargs="+")
    args = p.parse_args()
    key = bytes.fromhex(args.key.read_text().strip()) if args.roles != ["pxx1"] else None
    root = args.out.resolve()
    views = args.views.resolve()
    meta = compile_timed(views, root)
    with ThreadPoolExecutor(3) as pool:
        jobs = [
            pool.submit(simulate, root, views, k, m, role, key)
            for role in args.roles
            for k, m in meta.items()
        ]
        for j in jobs:
            j.result()
