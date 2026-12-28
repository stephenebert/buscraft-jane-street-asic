# Reproducing the 50 MHz layout

The [workflow](../../../.github/workflows/gds.yaml) checks the [input checksums](../qualification-inputs.sha256) before calling the pinned Tiny Tapeout action. The same top name was retained for fixture compatibility. The loader identifies the 50 MHz design with profile `0701`.

After global routing the [LibreLane step](../../../librelane_plugin_build7.py) checks the input database, DEF and netlist. The [OpenROAD script](eco.tcl) isolates 80 SRAM data connections, reroutes 12 status inputs and three data taps, changes selected drive strengths and repairs hold timing. It checks placement and updates routing before detailed routing resumes. The [receipt](repair.json) pins the resulting database, DEF and Verilog as well as the final DEF and netlist. The step stops on a digest mismatch.

- [Placement from the final DEF](placement.svg)
- [Checks and limitations](../../../docs/current-release.md#physical-implementation)
- [Proof and timing records](../../../results/build7/README.md)
