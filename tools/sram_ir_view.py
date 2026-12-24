# SPDX-License-Identifier: Apache-2.0
"""Generate a Metal4 obstruction view for the isolated IR calculation only.

Never load this view in a placement, routing, stream-out or precheck step.
The stock SRAM abstract blocks the empty gap between its two supply pins.
Check every such gap against the actual macro geometry before using it.
"""
import hashlib
import json
from pathlib import Path
import re
import sys

SRAM = "RM_IHPSG13_1P_512x16_c2_bm_bist"
LEF = "845c080938b5e9d1200774190430dad67eea7f1e209fb3094488614e70bb1c2c"
GDS = "478b0e29801c2c3d285c42b668a2e51f3326efc31c67793b77a5ee7c4ea11bf6"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def make_view(root, out):
    import klayout.db as k
    lef = root / "lef" / (SRAM + ".lef")
    gds = root / "gds" / (SRAM + ".gds")
    require(digest(lef) == LEF and digest(gds) == GDS, "Unreviewed SRAM master")
    lib = k.Layout()
    lib.read(str(gds))
    require(lib.top_cell().name == SRAM and abs(lib.dbu - .001) < 1e-10, "Unexpected SRAM or DBU")
    top = lib.top_cell()
    layers = {}
    for pair in [(50, 0), (50, 2), (49, 0)]:
        layer = lib.find_layer(*pair)
        require(layer is not None, f"Missing SRAM layer {pair}")
        shapes = k.Region(top.begin_shapes_rec(layer))
        require(not shapes.is_empty(), f"Empty SRAM layer {pair}")
        layers[pair] = shapes
    raw = lef.read_text()
    before, obs = raw.split("  OBS\n")
    header, metal = obs.split("    LAYER Metal4 SPACING 0.21 ;\n")
    pin1 = before.split("  PIN VDD!\n")[1].split("  END VDD!\n")[0]
    pin2 = before.split("  PIN VDDARRAY!\n")[1].split("  END VDDARRAY!\n")[0]
    cols = re.findall(r"RECT ([\d.]+) 45\.465 ([\d.]+) 191\.34 ;", pin2)
    require(len(cols) == len(set(cols)) == 16, "Unexpected SRAM pin count")
    windows = []
    for x1, x2 in sorted(cols, key=lambda v: float(v[0])):
        require(f"RECT {x1} 0 {x2} 38.825 ;" in pin1, "Mismatched supply contacts")
        left, right = (round(float(x)*1000) for x in [x1, x2])
        require(right-left == 2810, "Unexpected pin width")
        box = k.Box(left, 39085, right, 45205)
        for pair, layer in layers.items():
            require((layer & k.Region(box.enlarged(259))).is_empty(),
                    f"Metal or via in clearance zone {pair} at {x1}")
        # A positive control guards against a wrong scale or empty geometry.
        for lo, hi in [(38820, 38825), (45465, 45470)]:
            contact = k.Region(k.Box(left, lo, right, hi))
            require((contact - layers[50, 0]).is_empty(), "Missing supply metal at pin edge")
        rows = [m for m in re.finditer(r"^      RECT ([\d.]+) 39\.085 ([\d.]+) 45\.205 ;$", metal, re.M)
                if float(m[1]) < float(x1) < float(x2) < float(m[2])]
        require(len(rows) == 1, "Unexpected Metal4 obstruction")
        row, = rows
        # Keep both flanks intact. Do not enlarge, move or combine pin shapes.
        metal = metal.replace(row[0], f"      RECT {row[1]} 39.085 {x1} 45.205 ;\n"
                                      f"      RECT {x2} 39.085 {row[2]} 45.205 ;")
        windows.append([left, 39085, right, 45205])
    view = out / "analysis.lef"
    require(view.resolve() != lef.resolve(), "Analysis view must be separate")
    view.write_text(before + "  OBS\n" + header + "    LAYER Metal4 SPACING 0.21 ;\n" + metal)
    proof = dict(pdk_lef=LEF, pdk_gds=GDS, analysis_lef=digest(view), master=SRAM,
                 empty_boxes_nm=windows, checked_clearance_nm=259)
    (out / "sram-geometry.json").write_text(json.dumps(proof, indent=2)+"\n")
    print(f"Verified {len(windows)} empty SRAM corridors. Power analysis only.", flush=True)
    return view


if __name__ == "__main__":
    make_view(Path(sys.argv[1]), Path(sys.argv[2]))
