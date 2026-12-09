# Digital virtual bench

This bench connects independent simulated hosts to the protocol pins. It
runs without a board. The [test plan](PLAN.md) records the criteria. All
simulation clocks continue throughout the measurement. The loader is
idle during the transactions.

| Peer | What is varied or checked |
| --- | --- |
| HX711 reader | 5,001 ns period, 25 different phases relative to the 40 MHz core, data at 100 ns and just before clock fall |
| SPI host | 1,001 ns bit period, a one-bit turnaround gap, live CRC-8 reply and output-enable ownership |
| UART receiver | Per-frame start detection and mid-bit decoding at 980, 1,000 and 1,020 ns per bit |
| Sensor checker | Healthy, stale first B reading, next correct B reading, overlap with SPI and UART |
| Shared mailbox | A deliberately wrong read address must corrupt 13 of 14 request pairs |

The model uses independent 10 ns delays for each external input and each
return signal. The on-chip checker sees the resolved local sensor pad.
An earlier fixture delayed the whole input vector together. A transition
on one wire could then postpone a pending transition on a different wire.
The retained model delays each wire independently. The receiver captures
pad changes in picoseconds. It uses a digital connection and shortened
conversion waits. It does not simulate the analogue front end, cable
reflections, metastability, real board loading or physical silicon.

## Run from the checkout root

For a functional RTL trial with Python 3.9+ and Icarus Verilog, choose an
output directory that does not yet exist.

~~~sh
python3 -B -m experiments.build6.bench.run --out build/virtual-rtl
python3 -B -m experiments.build6.bench.decode build/virtual-rtl
~~~

For the timing trial use an Icarus build with specify and interconnect
support. Point FINAL at the routed final directory containing nl and sdf,
and LIBS at the IHP PDK libs.ref directory. Each run checks the original
cell, memory, interconnect and testbench identities. Optional
`--case-jobs 3` runs three peer cases per corner in parallel.

~~~sh
python3 -B -m experiments.build6.bench.run --out build/virtual-gates \
  --final "$FINAL" --libs "$LIBS"
python3 -B -m experiments.build6.bench.decode build/virtual-gates/nom_slow_1p08V_125C
~~~

The timing run also loads an [alternating-bit program](alternating.hex)
and steps each of 25 sensor pulses through all 25 integer-nanosecond
offsets in one core clock. Each sample has its own CSV row. The extra
delay control adds 10 ns to the slow-corner return path. It must miss
at least one deadline and still deliver every correct late sample.

The simulator takes the maximum field in each SDF tuple. The adapter
round-trips escaped names, splits SRAM data outputs into scalar ports,
and verifies unchanged IOPATH and INTERCONNECT counts. A separate
fixture compares both transitions on each of 16 data pins for all five
macros and three views against their SDF delays. Icarus skips standard
cell timing checks. The adapter omits conditional SRAM timing checks
and records their counts. Setup and hold require separate static analysis.
Fast logic uses −40 °C and the available fast SRAM model uses −55 °C.
