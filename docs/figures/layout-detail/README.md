# A closer look at the qualified layout

`qualified-layout-detail.png` replaces the dense all-layer preview in Figure 6.
The original image and physical evidence remain unchanged. The new image is
2100 × 960 pixels; use **468 × 213.94 points** in the write-up. An editable SVG
is also provided.

The left panel shows the actual 1,289.28 × 710.64 µm outline and **Metal4**.
The marked region is enlarged at right: **x = 610–670 µm, y = 330–366 µm**.
That panel shows **Metal1, Via1 and Metal2**, plus 189 placed-cell outlines.
The 10 µm scale bar applies to the enlarged panel. Layers are drawn together
in plan view; a visible crossing does not itself establish an electrical
connection. Other layers are omitted for legibility.

## Sources and checks

Rendering uses the [saved geometry](geometry.json.gz). Re-extraction also
requires the original `results/pin_routing_evidence/physical_qualification.json`,
which is absent from this checkout. The [provenance record](provenance.json)
identifies the inputs the generator checked.

| Input | SHA-256 |
| --- | --- |
| Qualified `tt_um_stephen_ebert_flex.gds` | `b60b836091920093c9a72cad900b94bbcc065852a7756981b52ffc7810d8dc86` |
| IHP `sg13cmos5l_stdcell.lef` | `c47c436758ae87288324aa1f5a84fcc8faf813bf19df1a400b32258fff4e1219` |
| IHP `sg13cmos5l.map` | `b02e4d9966222e13c9fd2b994f1a8951d4d748afea128ce3f5b2360feab12c68` |

The qualified layer map gives Metal1 = 8/0, Via1 = 19/0, Metal2 = 10/0 and
Metal4 = 50/0. Geometry includes GDS polygon and PATH records, reference
transforms and repetitions. Selected detail layers are clipped and united on
the source's 0.001 µm grid. Cell outlines use the qualified LEF macro sizes
and corresponding GDS placement transforms, including filler/decap cells;
they are placement boundaries, not transistor or engine boundaries.

The spatially filtered extraction is compared with gdstk's direct
full-hierarchy flattening. All three enlarged layers have **zero XOR area**.
This is a consistency check using the same geometry library, not an independent
physical verification. The exact areas, source hashes, figure hashes and units
are in [`provenance.json`](provenance.json). IHP source attribution and terms
remain in the repository's [third-party inventory](../../third-party-materials.md).

No layout, routing, timing or manufacturing check was rerun. This is an
illustration of already-qualified geometry, not a chip photograph, a new
qualification result or an inferred engine floorplan.

## Reproduce

To redraw the checked, retained geometry, use Python with Matplotlib:

```sh
python3 docs/figures/layout-detail/create_figure.py
```

`geometry.json.gz` stores the extracted coordinates and their source identities.
With the original qualified exports and gdstk installed, repeat extraction
and the flattening comparison:

```sh
python3 docs/figures/layout-detail/create_figure.py --extract \
  --gds /absolute/path/tt_um_stephen_ebert_flex.gds \
  --cell-lef /absolute/path/sg13cmos5l_stdcell.lef \
  --layer-map /absolute/path/sg13cmos5l.map
```

Different source hashes are refused. Omitting the paths uses the local paths
recorded in the qualification receipt. Rendering needs no simulator, network
or physical-design run. SVG IDs and date metadata are fixed for repeatable
output with the same renderer and fonts.

Suggested caption:

> Figure 6. Qualified Buscraft layout, 1,289.28 × 710.64 µm. Left: the full outline
> and Metal4, with the magnified region marked. Right: actual Metal1, Via1 and
> Metal2 geometry with placed-cell outlines from the qualified GDS and LEF.
> Other layers are omitted for legibility. This renders the retained layout;
> it is not a chip photograph or a new physical check. [E12]
