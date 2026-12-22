# SPDX-License-Identifier: Apache-2.0
"""Rebuild the physical kit's propagation views and replay the live reload."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import re
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

HERE = Path(__file__).resolve().parent
PILOT = HERE.parent
ROOT = PILOT.parents[1]
sys.path[:0] = [str(ROOT), str(PILOT)]
from verify import inspect
import run as pilot
from experiments.build6.bench.views import prepare
from experiments.build7.blind import run as base

sys.path.insert(0, str(ROOT / "experiments/wire-delay"))
import wire_delay

MANIFEST = ROOT / "results/build7/census/delay-inputs.json"
DIGEST = "3f2d5d47ab6484e818f552b3b9413f34670eeb3b65924d410466329008243481"


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def require(ok, why):
    if not ok:
        raise ValueError(why)


def compile_gates(kit, out):
    require(__debug__ and sha(MANIFEST) == DIGEST, "run without -O, check delay manifest")
    meta = json.loads(MANIFEST.read_bytes())
    require(sha(base.LOADER) == base.FREEZE["files"][base.LOADER.name], "loader tasks")
    require(sha(kit) == base.FREEZE["physical_zip"], "physical kit SHA-256")
    with ZipFile(kit) as z:
        packet = out / "build7-qualification.zip"
        packet.write_bytes(z.read(packet.name))
    require(sha(packet) == base.FREEZE["qualification_zip"], "qualification SHA-256")
    final, libs = out / "final", out / "libs"
    with ZipFile(packet) as z:
        for model in (*base.CELLS, *base.RAM):
            lib = "sg13cmos5l_sram" if model in base.RAM else "sg13cmos5l_stdcell"
            folder = libs / lib / "verilog"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / model).write_bytes(z.read("models/" + model))
        z.extract("final/nl/" + base.NET, out)
        for corner in meta["views"]:
            # Restore only the registered DATE field on a disposable copy.
            # The full original and adapted file hashes must then match.
            (name,) = [n for n in z.namelist() if n.startswith(f"final/sdf/{corner}/")]
            body, count = re.subn(
                rb'(?m)^ \(DATE "[^"]+"\)$', b' (DATE "Sun Dec  6 11:48:49 2026")', z.read(name)
            )
            require(count == 1, "SDF date")
            path = out / name
            path.parent.mkdir(parents=True)
            path.write_bytes(body)
    sources, inputs, views = prepare(final, libs, out)
    require(meta == dict(inputs=inputs, views=views), "model, SDF or arc inventory")
    bench = out / "guarded.sv"
    bench.write_text(wire_delay.instrument((HERE / "timed.sv").read_text(), dut="bench.dut"))
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-gspecify",
            "-ginterconnect",
            "-Tmax",
            "-s",
            "timed",
            "-I",
            base.LOADER.parent,
            "-o",
            out / "timed.vvp",
            *sources,
            PILOT / "pilot.sv",
            bench,
        ],
        check=True,
    )
    return views


def simulate(out, corner, case):
    folder = out / f"{corner}-{case}"
    folder.mkdir()
    pilot.setup(folder)
    with (folder / "run.log").open("w") as log:
        wire_delay.run_verified(
            [
                "vvp",
                "../timed.vvp",
                f"+SDF=../{corner}.sdf",
                f"+S={case}",
                "+X=52D3",
                "+Y=BA17",
                "+PHASE=0",
            ],
            cwd=folder,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    print(corner, "swap" if case else "control", "recorded", flush=True)


def save_record(out, views):
    packet = out / "captures.zip"
    images = None
    with ZipFile(packet, "x") as z:
        for corner in views:
            for flag, label in enumerate(["control", "swap"]):
                folder = out / f"{corner}-{flag}"
                current = {
                    f: sha(folder / (f + ".hex")) for f in ("modbus", "pulse", "rtc", "spi", "uart")
                }
                require(current == pilot.IMAGES, "different firmware between runs")
                images = current
                log = (folder / "run.log").read_text()
                require("Done 140 frames" in log, "incomplete simulation")
                # Normalize the ephemeral directory and omit the absolute $finish path.
                log = re.sub(r"(?m)^SDF WARNING: .*/", "SDF WARNING: ../", log)
                log = (log.split("Done 140 frames")[0] + "Done 140 frames\n").encode()
                events = (folder / "edges.txt").read_bytes()
                pins = bytes.fromhex((folder / "pins.hex").read_text())
                for name, body in [("edges.txt", events), ("pins.bin", pins), ("run.log", log)]:
                    z.writestr(
                        ZipInfo(f"{corner}/{label}/{name}"),
                        body,
                        compress_type=ZIP_DEFLATED,
                        compresslevel=9,
                    )
    summary = dict(
        simulator=subprocess.check_output(
            ["vvp", "-V"], stderr=subprocess.STDOUT, text=True
        ).splitlines()[0],
        physical_zip_sha256=base.FREEZE["physical_zip"],
        delay_inputs_sha256=DIGEST,
        source_sha256={
            p.name: sha(p) for p in (base.LOADER, PILOT / "pilot.sv", HERE / "timed.sv")
        },
        firmware_sha256=images,
        corners=inspect(packet),
    )
    (out / "results.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--physical", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True, help="fresh directory")
    p.add_argument("--jobs", type=int, default=2)
    args = p.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    views = compile_gates(args.physical, out)
    with ThreadPoolExecutor(args.jobs) as workers:
        jobs = [workers.submit(simulate, out, corner, flag) for corner in views for flag in (0, 1)]
        for job in jobs:
            job.result()
    result = save_record(out, views)
    expected = json.loads((HERE / "results.json").read_bytes())
    for key in expected:
        if key != "simulator":
            require(result[key] == expected[key], f"different result for {key}")
    print("PASS, reproduced all recorded inputs and outputs.")


if __name__ == "__main__":
    main()
