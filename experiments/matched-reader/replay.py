# SPDX-License-Identifier: Apache-2.0
"""Regenerate the six matched SDF recordings from the physical kit."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

from check import HERE, ROOT, MANIFEST, LOADER, BRIDGE, inspect, require, stimulus

sys.path.insert(0, str(ROOT))
from examples.build7.bridge.firmware import programs
from experiments.build6.bench.views import prepare
from experiments.build7.blind import run as base

sys.path.insert(0, str(ROOT / "experiments/wire-delay"))
import wire_delay


def build(physical, work):
    require(__debug__, "the adapter requires assertions")
    require(
        sha256(LOADER.read_bytes()).hexdigest() == base.FREEZE["files"][LOADER.name],
        "loader",
    )
    require(
        sha256(MANIFEST.read_bytes()).hexdigest()
        == json.loads((MANIFEST.parent.parent / "hx711-sdf.json").read_bytes())[
            "input_manifest_sha256"
        ],
        "delay manifest",
    )
    data = physical.read_bytes()
    require(sha256(data).hexdigest() == base.FREEZE["physical_zip"], "physical kit")
    with ZipFile(BytesIO(data)) as kit:
        packet = kit.read("build7-qualification.zip")
    require(
        sha256(packet).hexdigest() == base.FREEZE["qualification_zip"], "qualification"
    )
    manifest = json.loads(MANIFEST.read_bytes())
    libs = work / "libs"
    with ZipFile(BytesIO(packet)) as z:
        for model in (*base.CELLS, *base.RAM):
            lib = "sg13cmos5l_sram" if model in base.RAM else "sg13cmos5l_stdcell"
            folder = libs / lib / "verilog"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / model).write_bytes(z.read("models/" + model))
        z.extract("final/nl/" + base.NET, work)
        for corner in manifest["views"]:
            (name,) = [p for p in z.namelist() if p.startswith(f"final/sdf/{corner}/")]
            # Restore only the DATE on a disposable copy. Compare the full
            # file digest plus adapted model, propagation arcs and omissions.
            body, changes = re.subn(
                rb'(?m)^ \(DATE "[^"]+"\)$',
                b' (DATE "Sun Dec  6 11:48:49 2026")',
                z.read(name),
            )
            require(changes == 1, "SDF date")
            dest = work / name
            dest.parent.mkdir(parents=True)
            dest.write_bytes(body)
    sources, inputs, views = prepare(work / "final", libs, work)
    require(manifest == dict(inputs=inputs, views=views), "model or delay inventory")
    bench = work / "guarded.sv"
    bench.write_text(wire_delay.instrument((HERE / "reader.sv").read_text(), dut="dut"))
    with (work / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-gspecify",
                "-ginterconnect",
                "-Tmax",
                "-s",
                "reader",
                "-I",
                LOADER.parent,
                "-o",
                work / "timed.vvp",
                *sources,
                bench,
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    return views


def firmware():
    images = {"schedule.txt": stimulus()}
    ref = json.loads(BRIDGE.read_bytes())["captured_sha256"]
    for i, words in enumerate(programs(stale_once=True)):
        body = "".join(f"{word:04x}\n" for word in words).encode()
        name = f"e{i}.hex"
        require(
            sha256(body).hexdigest() == ref["stale/" + name], "bridge program changed"
        )
        images[name] = body
    return images


def simulate(work, corner, load):
    run = work / f"{corner}-{load}"
    run.mkdir()
    for name, body in firmware().items():
        (run / name).write_bytes(body)
    with (run / "run.log").open("w") as log:
        wire_delay.run_verified(
            ["vvp", "../timed.vvp", f"+SDF=../{corner}.sdf", f"+LOAD={load}"],
            cwd=run,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    print(corner, "four" if load else "one", "complete", flush=True)
    return run


def package(work, runs):
    packet = work / "captures.zip"
    with ZipFile(packet, "x") as z:

        def write(name, data):
            z.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED, compresslevel=9)

        for name, body in firmware().items():
            require(
                all((run / name).read_bytes() == body for run in runs.values()), name
            )
            write(name, body)
        for (corner, load), run in runs.items():
            prefix = corner + ("/four/" if load else "/one/")
            # Paths printed by the simulator vary with the local directory.
            log = (run / "run.log").read_bytes()
            log = re.sub(rb"(?m)^SDF WARNING: .*/", b"SDF WARNING: ", log)
            log = re.sub(rb"(?m)^.*: \$finish called at .*\n", b"", log)
            write(prefix + "run.log", log)
            write(prefix + "events.txt", (run / "events.txt").read_bytes())
    result = inspect(packet)
    result["simulator"] = subprocess.check_output(
        ["vvp", "-V"], stderr=subprocess.STDOUT, text=True
    ).splitlines()[0]
    (work / "results.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n"
    )
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--physical", required=True, type=Path, help="Buscraft-physical.zip")
    p.add_argument("--out", required=True, type=Path, help="new work directory")
    p.add_argument("--jobs", type=int, default=2)
    args = p.parse_args()
    work = args.out.resolve()
    work.mkdir(parents=True)
    views = build(args.physical, work)
    with ThreadPoolExecutor(args.jobs) as pool:
        tasks = {
            (c, n): pool.submit(simulate, work, c, n) for c in views for n in (0, 1)
        }
        runs = {k: future.result() for k, future in tasks.items()}
    report = package(work, runs)
    expected = json.loads((HERE / "results.json").read_bytes())
    for key in expected.keys() - {"simulator"}:
        require(report[key] == expected[key], "different " + key)
    print("PASS. All six traces match the saved recordings.")


if __name__ == "__main__":
    main()
