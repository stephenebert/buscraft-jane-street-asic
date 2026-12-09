# SPI recovery and JTAG at 40 MHz

This additive experiment runs the byte-operation candidate through the existing
recovering SPI and JTAG applications. The production RTL, historical fixtures,
plans and 20 MHz default programs remain unchanged.

The SPI waveform stays at 312.5 kHz. Its 50 ns reply setup/hold requirement and 800 ns
deselection bound are preserved. Doubling LIMIT 256 to 512 retains the 3.2768 ms
watchdog, and doubling UART 128 to 256 cycles retains 156,250 baud. Both pin
mappings run all 256 command values, short selections, aborts at every bit,
byte-boundary aborts, recovery, long idle and a selected-clock stall. Two 40 MHz
phases are sampled, with 20 MHz controls. Each busy UART trace must equal an
isolated trace for the full capture interval. Removing CS polling is a
deliberate negative control and must fail the same release check.

JTAG preserves 200 ns TMS-clock high time, 250 ns data-clock high time and 450 ns
steady low time by accounting for instruction overhead in each wait. The
40 MHz matrix covers all 16 initial TAP states on both engines. Four reset clocks
from SHIFTIR must give incorrect IDCODE readback; five must converge. UART
remains 312,500 baud, and each complete output/enable trace is compared with an
isolated execution of equal duration. A synthetic TAP supplies IDCODE and BYPASS.

Every capture includes a separate file of actual project-clock rising edges.
The observer requires 25 ns or 50 ns cadence throughout the complete recorded
interval, including both ends. This prevents a declared 40 MHz profile or a short
valid prefix from standing in for an actual 40 MHz execution.

```sh
python3 -B -m unittest experiments.clock40_protocol_paths.test_paths
python3 experiments/clock40_protocol_paths/run.py \
  --output build/NEW_PROTOCOL_RUN \
  --iverilog /absolute/path/to/iverilog --vvp /absolute/path/to/vvp
```

The runner copies source inputs and executes a fresh Python subprocess using
that snapshot. It records commands, tool/source hashes, raw pins, clock edges
and readbacks. Existing output directories are rejected. `--quick` is an
explicit engineering subset and never the complete migration result.

These are digital RTL tests. They do not include routed delays, SDF, physical
pads, board timing, metastability or silicon measurements. The two SPI phases
are representative cases, not an exhaustive phase proof. JTAG covers one
synthetic target rather than arbitrary chains or a commercial device.
