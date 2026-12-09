# SPDX-License-Identifier: Apache-2.0
"""Reproduce the three propagation views from the private physical download."""

from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from ...build6.bench.views import prepare
from .bench import base


def extract(out):
    base.require(__debug__, "do not run with -O")
    base.check_inputs()
    archive = Path(os.environ["B7_PHYSICAL"])
    base.require(base.digest(archive.read_bytes()) == base.FREEZE["physical_zip"], "physical kit")
    registered = base.ROOT / "results/build7/census/delay-inputs.json"
    receipt = json.loads((registered.parent.parent / "hx711-sdf.json").read_text())
    base.require(
        base.digest(registered.read_bytes()) == receipt["input_manifest_sha256"], "registered views"
    )
    expected = json.loads(registered.read_text())
    out.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as tmp, ZipFile(archive) as kit:
        final = Path(tmp) / "final"
        libs = Path(tmp) / "libs"
        raw = kit.read("build7-qualification.zip")
        base.require(base.digest(raw) == base.FREEZE["qualification_zip"], "hosted archive")
        with ZipFile(BytesIO(raw)) as z:
            for name in (base.NET, *base.RAM, *base.CELLS):
                target = (
                    final / "nl"
                    if name == base.NET
                    else libs
                    / ("sg13cmos5l_sram" if name in base.RAM else "sg13cmos5l_stdcell")
                    / "verilog"
                )
                target.mkdir(parents=True, exist_ok=True)
                data = z.read(("final/nl/" if name == base.NET else "models/") + name)
                base.require(base.digest(data) == expected["inputs"][name], name)
                (target / name).write_bytes(data)
            for corner, meta in expected["views"].items():
                target = final / "sdf" / corner
                target.mkdir(parents=True)
                (name,) = [
                    p
                    for p in z.namelist()
                    if p.startswith("final/sdf/" + corner + "/") and p.endswith(".sdf")
                ]
                # Only on a temporary copy, restore the date of the local route.
                # Its registered full-file digest must then match byte for byte.
                data, n = re.subn(
                    rb'(?m)^ \(DATE "[^"]+"\)$', b' (DATE "Sun Dec  6 11:48:49 2026")', z.read(name)
                )
                base.require(
                    n == 1 and base.digest(data) == meta["original"],
                    corner + " SDF differs beyond date",
                )
                (target / Path(name).name).write_bytes(data)
        _, inputs, views = prepare(final, libs, out)
        base.require(
            expected == dict(inputs=inputs, views=views), "reconstructed propagation views"
        )
    (out / "inputs.json").write_bytes(registered.read_bytes())
    print("Three delay views and both model adaptations matched the registered hashes.")


if __name__ == "__main__":
    extract(Path(sys.argv[1]).resolve())
