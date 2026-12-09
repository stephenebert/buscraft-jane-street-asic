# The physical repair in candidate 03

The selected Build 6 layout includes a 23-buffer repair after global
routing. The [LibreLane step](../../../librelane_plugin_build6.py) runs
automatically in the [layout workflow](../../../.github/workflows/gds.yaml).
Hosted run 47606329584 reproduced the repaired netlist and DEF exactly.
The GDS files differed only in their timestamps. The four firmware engines,
five SRAM placements, clock period and signoff constraints stayed fixed.

## Rebuild from source

Run the layout workflow manually from the selected revision. It uses
Tiny Tapeout’s pinned GDS action, support tools and LibreLane 3.1.0.dev4.
Before hardening it verifies the [18 registered inputs](../qualification-inputs.sha256).
The repair checks the input ODB, DEF and netlist before adding any buffers.
It then compares all three repaired files to the [registered hashes](repair.json).
The [collector](../collect_qualification.py) checks the final netlist and DEF.
An unexpected checkpoint fails the build. A different toolchain or layout
requires a new qualification.

## Routing history

| Attempt | Physical change | Outcome |
| --- | --- | --- |
| 01 | 250 µm wire-repair limit | Slow reset-to-status setup missed by 0.168 ns. Some SRAM edges, one load and one fanout exceeded limits. All ten local prechecks passed. |
| 02 | Relax the repair length to 500 µm | Setup closed, but 29 slow-corner transitions exceeded the slew limit. Stopped after extraction. |
| 03 | Keep 250 µm and apply a targeted buffer repair after global routing | Setup and hold closed at all three corners. No final slew, fanout or capacitance violations. |

The [repair](eco.tcl) adds 20 buffers between weak address drivers and
instruction SRAMs, one on shared memory output bit 6 and one to split the
overloaded net. The final buffer connects the status gate to an earlier
branch of the same enable tree. All 23 added buffers are non-inverting.
An independent digital proof checks the resulting netlist against the
original RTL. The repair depends on the original checkpoint's exact
instance names. The replay checks the checkpoint digest first.

## Recreate the intermediate state

With the recorded LibreLane image already cached, point RUN at candidate
01's run directory and LIBS at the IHP libs.ref folder. From the source
root, use a fresh destination.

~~~sh
python3 -B experiments/build6/physical/replay.py --run "$RUN" --libs "$LIBS" \
  --out build/physical-repair
~~~

The [receipt](repair.json) identifies the original database, image and
three generated outputs. For the local routed trial, the improved
database, DEF and Verilog replaced those views in a copy of the original
post-global-route state. The old powered netlist was dropped. LibreLane
resumed at OpenROAD.DetailedRouting, regenerated the powered netlist,
reran extraction and used the stock 25 ns clock and 10 ns each-way I/O
allowances for signoff. The placement-only 22 ns sensor output constraint
is not a signoff relaxation.

The SRAM flow treats the array internals as black boxes in LVS and uses
the SRAM-example setting that disables Magic DRC. The local Tiny Tapeout
precheck uses KLayout DRC. Audit the GDS against the foundry SRAM master
and verify supply contacts after extending the stripes. The early power
report precedes that extension. It cannot establish final connectivity.
