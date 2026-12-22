# Buscraft routed timing table

[routes.json](routes.json) contains the paths for the exact laid-out
netlist. The SHA-256 values at the top identify the inputs. The offline
checks use these numbers without invoking OpenSTA.

To extract the table again from prepared timing files, run from this
directory. Set AUDIT to a directory with the netlist, SPEF and Liberty
files at the paths listed in the table. Copy the supplied [10 ns SDC](screen.sdc)
to AUDIT/screen.sdc. The original stock file used 8 ns each way. MODELS contains the three adapted SDFs in ns,
without any simulator-specific unit conversions. STA is the path to the
OpenSTA executable. The original version is in the table.

~~~sh
python3 -B extract.py --sta "$STA" --audit "$AUDIT" --models "$MODELS" \
    --logs "$WORK/reports" --output "$WORK/reports/rebuilt.json"
cmp routes.json "$WORK/reports/rebuilt.json"
~~~

## Reading the table

Each `corners` entry contains zero-based arrays. Index `inputs`, `outputs` and
`oe` by engine, logical pin, then UIO number. Each of the 128 entries in each
array has a `rise` and a `fall` record. The paths run from UIO to `input_meta`,
from `pins` to UIO data, and from `directions[4*engine+logical]` to UIO enable.
`sync[engine][logical]` checks the first to second synchronizer stage.
`commit[engine][logical_in][logical_out]` checks `input_sync` to `pins`.
`registers` identifies the actual flops by their Q nets. The script verifies
endpoints, slacks and edge polarity, and fails on missing checks or warnings.

`max` and `min` give setup and hold **slack** in ns. The parent record gives
the smaller slack over both polarities. The timing audit SDC uses a 20 ns
clock, 10 ns on each external leg, 0.25 ns uncertainty and 0.95/1.05 delay
derates. All views use the same nominal SPEF. The fast view uses an SRAM
library at −55 °C with standard cells at −40 °C.

| View | Global setup | Global hold | Worst input setup | Worst data setup | Worst OE setup |
|---|---:|---:|---:|---:|---:|
| Slow | 0.386967 | 0.706066 | 5.031847 | 1.018861 | 2.979606 |
| Typical | 3.807008 | 0.349361 | 6.827073 | 4.241977 | 5.488552 |
| Fast | 5.860851 | 0.149471 | 7.881134 | 6.120579 | 6.906587 |

## Phase and delay estimates

* Relative to the ideal reference edge, the input setup limit is
  `setup_ns = max − 10` and the hold limit is `hold_ns = 10 − min`.
  An input transition between those limits has uncertain capture. The
  output's `early_ns` and `late_ns` are derated data arrival times. These
  quantities retain the SDC driving cell model.
* A second pass unsets derates in memory and measures elapsed time from
  each top-level port, removing the driving cell increment. The nominal
  input crossover `boundary_ns = clock_ns − data_ns` compares arrivals at
  the same first-stage flop. An isolated transition before this phase
  reaches D before the clock in this idealized model. Output `delay_ns`
  measures from the rising clock port to the UIO transition. These nominal
  estimates omit setup, hold and uncertainty margins.
* The SDF estimates follow the same pin sequences, taking the max column
  for each destination edge on the default IOPATH and INTERCONNECT arcs.
  The signed input crossover is `sdf_boundary_ps` and the clock-to-output
  delay is `sdf_delay_ps`. The `_range_ps` pairs span per-arc extrema over
  default and conditional arcs on that path. They do not resolve internal
  logic states. SDF can include a nonzero wire from a port to its first buffer.

| Prefix | IOPATH precision | INTERCONNECT precision |
|---|---|---|
| `sdf_` | 1 ps | 1 ps |
| `sdf10_` | 10 ps | 10 ps |
| `sdfmix_` | 10 ps | 1 ps |
| `sdf_cell_only_` | 1 ps | omitted |
| `sdf10_cell_only_` | 10 ps | omitted |

The 10 ps variants round each arc separately to the nearest 10 ps, ties up,
to explore the standard cells' declared precision. These are alternative
annotation assumptions. This extraction cannot establish which arcs a
simulator applies. It does not test dynamic hazards, metastability, routing
conflicts or firmware sequencing. External cable, board, pad and receiver
delays require separate modeling. The SDC's 10 ns constraints are already
reflected in slack and are absent from the SDF sums.
