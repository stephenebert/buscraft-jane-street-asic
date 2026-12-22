# SPDX-License-Identifier: Apache-2.0
"""Probe local VVP behavior. Optionally check a real clock net on the routed chip."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from wire_delay import HERE, MANIFEST, calibrate, require, run_verified


def prepare_models(kit, work):
    """Extract only the physical inputs. The chip probe runs with reset asserted."""
    sys.path.insert(0, str(HERE.parents[1]))
    from experiments.build6.bench.views import prepare
    from experiments.build7.blind import run as base

    require(__debug__, "the model adapter needs assertions")
    require(sha256(kit.read_bytes()).hexdigest() == base.FREEZE["physical_zip"], "physical kit")
    with ZipFile(kit) as package:
        packet = package.read("build7-qualification.zip")
    require(sha256(packet).hexdigest() == base.FREEZE["qualification_zip"], "qualification kit")
    final = work / "final"
    libs = work / "libs"
    table = json.loads(MANIFEST.read_bytes())
    with ZipFile(BytesIO(packet)) as files:
        for model in (*base.RAM, *base.CELLS):
            kind = "sg13cmos5l_sram" if model in base.RAM else "sg13cmos5l_stdcell"
            dest = libs / kind / "verilog" / model
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(files.read("models/" + model))
        files.extract("final/nl/" + base.NET, work)
        for name, spec in table["views"].items():
            (member,) = [
                p
                for p in files.namelist()
                if p.startswith(f"final/sdf/{name}/") and p.endswith(".sdf")
            ]
            # Restore only the local DATE header, as in the registered timing replay.
            data, count = re.subn(
                rb'(?m)^ \(DATE "[^"]+"\)$',
                b' (DATE "Sun Dec  6 11:48:49 2026")',
                files.read(member),
            )
            require(count == 1 and sha256(data).hexdigest() == spec["original"], name)
            path = work / member
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    sources, inputs, views = prepare(final, libs, work)
    require(table == dict(inputs=inputs, views=views), "different propagation models")
    return sources, views


def build(kit, work):
    files, views = prepare_models(kit, work)
    args = [
        "iverilog",
        "-g2012",
        "-DTIMED",
        "-gspecify",
        "-ginterconnect",
        "-Tmax",
        "-I",
        HERE,
        "-s",
        "chip_probe",
        "-o",
        "chip.vvp",
        *files,
        HERE / "chip_probe.sv",
    ]
    subprocess.run(args, cwd=work, check=True)
    name = "nom_slow_1p08V_125C"
    return work / (name + ".sdf"), views[name]["skipped_sections"]


def inspect(output, skipped):
    lines = output.splitlines()
    warnings = lines[:-2]
    require(
        len(set(warnings)) == len(warnings) == skipped
        and all(
            line.startswith("SDF WARNING:") and line.endswith("TIMINGCHECK not supported.")
            for line in warnings
        ),
        "unexpected simulation diagnostics",
    )
    require(
        lines[-2] == "Clock wire verified, rise 223 ps, fall 194 ps"
        and "$finish called" in lines[-1],
        "incomplete chip probe",
    )
    print(lines[-2])
    print(f"Propagation only. Skipped {len(warnings)} timing-check sections.")


def chip(kit):
    with TemporaryDirectory() as temp:
        work = Path(temp)
        sdf, skipped = build(kit, work)
        result = run_verified(
            ["vvp", "chip.vvp", "+SDF=" + str(sdf)],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=True,
        )
        inspect(result.stdout, skipped)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", type=Path, help="also simulate the slow view from this kit")
    options = parser.parse_args()
    print("Icarus mode", calibrate())
    print("Both probe variants passed at 223, 303, 479, 559 and 759 ps.")
    if options.physical:
        chip(options.physical.resolve())
