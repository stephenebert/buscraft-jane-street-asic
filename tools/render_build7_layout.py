# SPDX-License-Identifier: Apache-2.0
"""Plot selected geometry in the hosted Build 7 GDS.

Usage: python render_build7_layout.py Buscraft-physical.zip build7-layout.png
Tested with Python 3.13, gdstk 1.0.2, NumPy 2.2.6, OpenCV 4.12 and Pillow 10.4.
The display excludes fill and decap instances. It shows standard-cell bounds,
standard-cell Metal1, SRAM Metal1–4 and top-level Metal2–4. The drawing
datatypes are 8/0, 10/0, 30/0 and 50/0 in the IHP sg13cmos5l process map.
The colors distinguish memory from cells and routing.
"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cv2
import gdstk
import numpy as np
from PIL import Image

GDS = "e78b4d526c188e595c1aa1e722666aac03565aac6b23e15ba6bee7288bf782f4"
TOP = "tt_um_stephen_ebert_flex6"
SRAM = "RM_IHPSG13_1P_512x16_c2_bm_bist"


def read_layout(archive):
    with ZipFile(archive) as kit, ZipFile(BytesIO(kit.read("tt_submission.zip"))) as z:
        raw = z.read(f"tt_submission/{TOP}.gds")
    if sha256(raw).hexdigest() != GDS:
        raise ValueError("The GDS does not match the Build 7 release")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "layout.gds"
        path.write_bytes(raw)
        lib = gdstk.read_gds(str(path))
    (top,) = lib.top_level()
    if top.name != TOP or top.bounding_box() != ((0.0, 0.0), (1724.16, 710.64)):
        raise ValueError("Unexpected top cell or bounds")
    return top


def polygons(refs, layer):
    for ref in refs:
        yield from ref.get_polygons(layer=layer, datatype=0)


def rgb(code):
    return np.array(tuple(bytes.fromhex(code)), dtype=np.float32)


def render(top, output):
    cells = [
        r
        for r in top.references
        if r.cell.name.startswith("sg13cmos5l_")
        and "fill" not in r.cell.name
        and "decap" not in r.cell.name
    ]
    memories = [r for r in top.references if r.cell.name == SRAM]
    if (len(cells), len(memories)) != (31808, 5):
        raise ValueError("Unexpected instance counts")
    x, y = top.bounding_box()[1]
    width = 3200
    height = round(width * y / x)
    data = np.zeros((height, width, 3), np.float32) + rgb("0d243a")
    # Oversample each mask at 5x, with the GDS origin at lower left.
    scale = np.array([5 * width / x, -5 * height / y])
    offset = np.array([-0.5, 5 * height - 0.5])

    def paint(shapes, color, opacity):
        mask = np.zeros((5 * height, 5 * width), np.uint8)
        for shape in shapes:
            pts = (shape.points * scale + offset).round().astype(np.int32)
            cv2.fillPoly(mask, [pts], 255)
        alpha = (
            cv2.resize(mask, (width, height), interpolation=cv2.INTER_AREA).astype(
                np.float32
            )
            / 255
        )
        data[:] += opacity * alpha[..., None] * (rgb(color) - data)

    paint((gdstk.rectangle(*r.bounding_box()) for r in cells), "234563", 0.75)
    paint(polygons(cells, 8), "6598bd", 0.78)
    for layer, color, opacity in [
        (8, "aa5e20", 1),
        (10, "f2b342", 1),
        (30, "ffe295", 0.9),
        (50, "d97612", 0.85),
    ]:
        paint(polygons(memories, layer), color, opacity)
    for layer, color, opacity in [
        (10, "4289bb", 0.92),
        (30, "5ad5d2", 0.96),
        (50, "abe7f7", 0.61),
    ]:
        paint(top.get_polygons(depth=0, layer=layer, datatype=0), color, opacity)
    image = Image.fromarray(data.round().astype(np.uint8))
    image.quantize(144, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(
        output, optimize=True
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: render_build7_layout.py Buscraft-physical.zip build7-layout.png")
    render(read_layout(sys.argv[1]), sys.argv[2])
