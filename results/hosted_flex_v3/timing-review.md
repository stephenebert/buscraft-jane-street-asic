# Independent review of captured hosted timing

Run 38198023828, commit `5e537ad857f2fd96554e14f0e3de3108ee21ecc8`.

Result: **passed**. All 28 required physical metrics checked against the captured final results; fresh per-corner STA metrics agree.

| Corner | Setup slack (ns) | Hold slack (ns) | Raw / partial / filtered unannotated |
|---|---:|---:|---|
| nom_fast_1p32V_m40C | 28.502121 | 0.143417 | 128 / 0 / 0 |
| nom_slow_1p08V_125C | 26.681607 | 0.690946 | 128 / 0 / 0 |
| nom_typ_1p20V_25C | 27.838280 | 0.343336 | 128 / 0 / 0 |

No check_setup diagnostics, unpropagated clocks, violated paths, or STA warnings/errors were found. The 128 raw annotation exceptions per corner are clock-load-cell outputs, all verified unconnected in the final netlist. The filtered count is zero.

Per-corner slacks, zero violation counts and the 128 disconnected clock-load output exceptions match the retained local qualification. Equality is informational, not proof of hosted execution freshness. The annotation-filter subprocess records ORD-0039 (`.openroad ignored with -python`); its net filter output is empty.

Clock report headers contain a known display inconsistency in the inspected same-version LibreLane source: its propagated-clock branch sets the virtual label instead of the propagated label. The actual SDC, direct-property unpropagated report and expanded clock paths demonstrate propagated timing. This is documented rather than hidden.

All 18 non-clock inputs and 24 outputs have generic 10 ns I/O constraints. The clock is 50 ns with 0.25 ns uncertainty; 0.95/1.05 derates and 0.006 pF output loads are modeled. No false-path, multicycle, clock-group or disable-timing constraints appear in the exported SDC. These are block-level assumptions, not a board interface guarantee.

The final Magic GDS DRC log reports no errors and Netgen reports circuits match uniquely. LVS uses DEF/LEF extraction, not final-GDS transistor extraction.

Limits: nominal interconnect RC and three cell PVT corners; supported release remains 20 MHz. No SDF-annotated gate execution, board test or silicon measurement. This is an offline evidence review, not a new solver run.
