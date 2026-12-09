#!/usr/bin/env python3
"""Make two tiny public-only well-connectivity fixtures; does not run DRC.

python3 experiments/ihp_well_spacing_fixture.py
Then run the four KLayout commands printed on stderr. The candidate combines
gate cutting with netlist flattening. A reported NW.b1 marker is EXPECTED for
the separate-power candidate case. The shell runner adds flat-geometry controls.
Requires gdstk. The source cell retains IHP's Apache-2.0 provenance.
"""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shlex
import sys

import gdstk


REVISION = "2bbec755dc67ca3db0261c3d6163e15735d66710"
SOURCE_URL = ("https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/" + REVISION +
              "/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/gds/sg13cmos5l_stdcell.gds")
SOURCE_SHA256 = "54fd3679e868e1e5ac73fc738a5797b76b1b5739c201f8d73f9a25be30f4c94a"
CELL = "sg13cmos5l_inv_1"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_fixtures(source, output_dir):
    if sha256(source) != SOURCE_SHA256:
        raise ValueError("Expected the exact pinned public standard-cell GDS")
    library = gdstk.read_gds(source)
    if library.unit != 1e-6 or library.precision != 1e-9:
        raise ValueError("Expected micrometer units and nanometer GDS precision")
    cell = next(c for c in library.cells if c.name == CELL)
    if cell.references:
        raise ValueError("Expected the pinned inverter to be a leaf cell")
    wells = [p for p in cell.polygons if (p.layer, p.datatype) == (31, 0)]
    if len(wells) != 1:
        raise ValueError("Expected one rectangular nwell")
    (left, bottom), (right, top) = wells[0].bounding_box()
    if abs(wells[0].area() - (right - left) * (top - bottom)) > 1e-9:
        raise ValueError("Expected a rectangular nwell")
    gap = 1.0  # Above NW.b=0.62 um, below NW.b1=1.80 um.
    offset = right - left + gap
    pins = {label.text: label.origin for label in cell.labels if label.layer == 8}
    metal = [p for p in cell.polygons if (p.layer, p.datatype) == (8, 0)]
    output_dir.mkdir(parents=True, exist_ok=True)
    fixtures = []
    for variant in ("separate", "joined"):
        design = gdstk.Cell("ihp_two_well_" + variant)
        design.add(gdstk.Reference(cell), gdstk.Reference(cell, origin=(offset, 0)))
        # Actual M1 geometry, not identically named labels, joins the rails.
        for pin in (("VSS",) if variant == "separate" else ("VSS", "VDD")):
            x, y = pins[pin]
            bridge = gdstk.rectangle((x - 0.08, y - 0.08),
                                     (x + offset + 0.08, y + 0.08), layer=8)
            if not gdstk.boolean([bridge], metal, "and", precision=1e-6):
                raise ValueError("Bridge misses the first cell's rail")
            shifted = [p.copy().translate(offset, 0) for p in metal]
            if not gdstk.boolean([bridge], shifted, "and", precision=1e-6):
                raise ValueError("Bridge misses the second cell's rail")
            design.add(bridge)
        path = output_dir / (variant + ".gds")
        out = gdstk.Library(unit=library.unit, precision=library.precision)
        out.add(cell, design)
        out.write_gds(path, timestamp=datetime(2026, 1, 1))
        fixtures.append({"variant": variant, "path": str(path),
                         "sha256": sha256(path), "top": design.name})
    return {
        "pdk_revision": REVISION, "public_source_url": SOURCE_URL,
        "public_source_sha256": SOURCE_SHA256, "cell": CELL,
        "gdstk_version": gdstk.__version__, "unit_m": library.unit,
        "precision_m": library.precision, "well_gap_um": gap,
        "second_instance_x_um": offset, "same_net_minimum_um": 0.62,
        "different_net_minimum_um": 1.80, "fixtures": fixtures,
        "scope": "Synthetic intentional spacing violation, not a manufacturable layout or full-deck signoff",
        "expected": {
            "separate_uncut": "NW.b1 absent because the wells are falsely joined",
            "separate_gatecut": "NW.b1 present because the VDD/well nets differ",
            "joined_uncut": "NW.b1 absent because the wells are joined",
            "joined_gatecut": "NW.b1 absent because an actual M1 bridge joins VDD",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path,
                        default=Path("build/ihp-connectivity-public-stdcell.gds"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/ihp-well-spacing"))
    args = parser.parse_args()
    result = make_fixtures(args.library, args.output_dir)
    encoded = json.dumps(result, indent=2, sort_keys=True)
    (args.output_dir / "manifest.json").write_text(encoded + "\n")
    print(encoded)
    for fixture in result["fixtures"]:
        for mode in ("uncut", "gatecut"):
            stem = fixture["variant"] + "_" + mode
            command = ["klayout", "-b", "-r", "experiments/ihp_well_spacing_check.drc",
                       "-rd", "input=" + str(Path(fixture["path"]).resolve()),
                       "-rd", "variant=" + fixture["variant"], "-rd", "mode=" + mode,
                       "-rd", "net_flatten=" + ("true" if mode == "gatecut" else "false"),
                       "-rd", "report=" + str((args.output_dir / (stem + ".lyrdb")).resolve())]
            print(shlex.join(command), file=sys.stderr)


if __name__ == "__main__":
    main()
