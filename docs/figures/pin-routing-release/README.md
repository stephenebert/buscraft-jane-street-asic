# Figures for the Buscraft write-up

These replaced figures 1, 2, 6, 7 and 8 in the two-engine write-up. The
four diagrams retain the write-up's plain line-art style. They distinguish
executed simulation from proposed physical setup. SVGs are editable;
1300-pixel PNGs are intended for the document's 468-point text width.
The layout PNG retains its original 1000 × 551 pixels.

| Figure | File | Meaning |
| --- | --- | --- |
| 1 | `routing-internal-architecture.png` | Two 128-word engines, shared host transport and configurable pin routes. |
| 2 | `routing-linux-fixture.png` | Complete Linux simulation and the two separately tested cross-bank route maps. |
| 6 | `routing-qualified-layout.png` | Byte-identical image from the qualified physical flow. |
| 7 | `routing-physical-signal-paths.png` | Unbuilt Pi/MCP bench, explicit engine 0 cross-bank map and peer reservation release. |
| 8 | `routing-startup-first-test.png` | Unbuilt isolated manual-clock startup and HIGH/LOW test on engine 0's default UIO2. |

The physical bench uses engine 0 `(2, 0, 5, 3)`, writable mask `4`. It first
configures the stopped peer, engine 1, with `(4, 5, 6, 7)`, mask `13`, releasing
the UIO5 reservation. The initial isolated startup test deliberately uses
engine 0 `(0, 1, 2, 3)`, mask `4`; it does not require a peer remap. In both
cases the controller must read back the active descriptors. A final STOP
removes output drive but retains routing and reservations.

`figure-notes.json` gives concise captions, semantic descriptions, source
hashes and exact image hashes. The source commit is the verified `Buscraft`
release, `39baefd6d366a2acd9d109141b951e8599530738`. These figures add no test
results and do not modify the release evidence.

Generate with Python and Matplotlib:

```sh
python3 docs/figures/pin-routing-release/create_figures.py \
  --layout-source build/pin-routing-physical-02/runs/candidate/final/render/tt_um_stephen_ebert_flex.png
```

The default layout source is the byte-identical tracked copy at
`results/pin_routing_evidence/layout.png`, so a checkout can regenerate the
figure without the local physical-run directory. The generator rejects a
different layout hash. Its original render has not been cropped, recolored,
annotated or redrawn.

The diagrams are functional explanations, not circuit schematics or
measurements. Figure 7 omits power, pull-ups, biasing, connectors and board
revision details; use the assembly documentation before building. The timing
sequence in figure 8 is not drawn to scale. Assembled boards and manufactured
silicon remain untested.
