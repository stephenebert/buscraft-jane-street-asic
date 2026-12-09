# Buscraft 8×4 physical qualification

All five layouts completed the 74-stage LibreLane flow at 40 MHz and passed the official layout precheck and functional gate suite. The first unmodified baseline layout failed one fanout limit in each process corner. The other four layouts passed all 28 physical checks.

| Physical implementation | Routed standard cells (µm²) | Worst setup slack (ns) | Worst hold slack (ns) | Physical checks | Official prechecks | Gate tests |
|---|---:|---:|---:|---:|---:|---:|
| Unchanged RTL, first layout | 593,006 | +1.640052 | +0.147833 | 25/28 | 10/10 | 6/6 |
| Fused edge-shift RTL | 589,107 | +1.643439 | +0.147213 | 28/28 | 10/10 | 6/6 |
| Unchanged RTL, one-buffer repair | 593,024 | +1.671644 | +0.147750 | 28/28 | 10/10 | 6/6 |
| Edge-shift RTL with build 4 loader | 587,920 | +1.503890 | +0.144205 | 28/28 | 10/10 | 6/6 |
| Build 4 with sensor output path repair | 587,940 | +1.443869 | +0.142468 | 28/28 | 10/10 | 6/6 |

The last two rows use identical synthesized logic. Rerouting one output mux input and strengthening one NOR gate added 20 µm² of standard-cell area. This brought the sensor's worst modeled response below 100 ns under the original constraints. Both engines reported the expected build-4 identity on the routed netlist. [Sensor result and traces](../prepared_bit/RESULTS.md#does-build-4-meet-the-100-ns-deadline)

The first two rows are the matched source comparison. The fused implementation occupied 3,899 µm² less routed standard-cell area (0.66%). Each layout used the same 1,724.16 × 710.64 µm tile, 25 ns clock, 10 ns I/O budgets, nominal RC extraction, three signoff libraries and byte-identical SDC. Filler-inclusive area was 1,208,170 µm² in each flow report. The results cover this mapping and placement.

| Signed path | First unchanged layout | Fused layout | Repaired unchanged layout |
|---|---|---|---|
| Slow corner setup, 1.08 V, 125 °C | `rst_n → uo_out[7]` | `rst_n → uo_out[5]` | `rst_n → uo_out[3]` |
| Fast corner hold, 1.32 V, −40 °C | `_39252_ → _39253_` | `_39401_ → _39402_` | `_39252_ → _39253_` |

Each run recorded zero detailed-route DRC, Magic DRC, antenna and netlist-versus-layout errors. The raw and filtered annotation reports identified all open spare clock-buffer outputs. The audit verified their lack of loads and found zero partially annotated drivers. All three signoff corners have separate SDF exports and a common nominal SPEF per layout. The six gate tests use functional cell models. The protocol timing replays are recorded separately.

## Qualification evidence

The local receipts bind the RTL, tool, PDK, timing constraints, raw STA reports, final Verilog, GDS, LEF, nominal SPEF and three SDF files by SHA-256. Each gate and precheck result identifies the tested final views. The ten applicable prechecks and all six gate tests ran with zero skips. The official precheck's technology filter also lists ten checks specific to other technologies.

The retained records identify the physical audit, gate results and exported files for the [original edge-shift prototype](../prepared_bit/candidate-observations.json), [repaired baseline](../prepared_bit/baseline-observations.json) and [build 4](../prepared_bit/identified-route-observations.json). Build 4 also has a separate [sensor timing result](../prepared_bit/RESULTS.md#does-build-4-meet-the-100-ns-deadline). To inspect raw reports after rerunning the [qualification commands](README.md), open `audit.json`, `precheck/result.json` and `gate/result.json` in that run's output directory.

Detailed routing attached two antenna diodes to a first-baseline buffer that already drove eight loads. Its final fanout of ten exceeded the foundry limit of eight. The repair added one noninverting buffer and moved four mux pins onto its output. Synthesis and the immediate pre-repair netlist matched the original baseline byte for byte. The repair added 18 µm² to final routed standard-cell area. [Buffer repair and connectivity checks](fanout_eco.tcl)

The original baseline's first Linux KLayout run hit the local VM memory limit. The complete macOS KLayout 0.30.8 replay passed all ten upstream checks after supplying the pin-label deck's processor-count utility. The fused and repaired layouts each passed all ten checks on both Linux and macOS. The standard-cell flow, two discontinued default-mapping attempts, the original failed precheck receipts, tool pins and execution instructions are documented alongside this result. [Reproduction and earlier attempts](README.md)
