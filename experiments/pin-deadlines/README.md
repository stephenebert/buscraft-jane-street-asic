# Can I tell which engine will answer first?

I wrote `AA` to a JTAG USER register and read it back. On the third bit
TDO went low. The simulated reader saw the change after **68.589 ns on
engine 0**. I loaded the same 97 words on engine 3, kept the same pins and
replayed the same clocks. This time it took **88.545 ns**.

The reader got the byte right both times. I wanted to know whether I could predict
the extra clock before I ran the gates.

## Try that bit

From the repository root, with Python 3.9 or newer, run

~~~sh
python3 -B experiments/pin-deadlines/deadline.py jtag --corner slow --phase-ps 18500
python3 -B experiments/pin-deadlines/verify.py
~~~

Look for `fall` under E0 and E3. The first command sees only firmware and
[route data](routes/). The second reassembles the programs, regenerates the
forecasts and [decodes](decode.py) the recorded requests, output enables
and data. It checks the [scores](scores.json), [each transition](transitions.csv)
and both SPI comparisons below. No simulator, downloads or third-party packages
are needed. The check passes when it reproduces the mistakes too.

The phase is measured from a falling edge of the 50 MHz reference clock.
With 10 ns on the way in, a launch at 18.500 ns reaches UIO2 **1.500 ns
before** the next rising edge. At the slow corner that's early enough for
E0 and too late for E3. Both fall outside their respective input setup
and hold windows. The return trip from UIO3 takes another 10 ns.

## What I predicted

I [fixed the test](PLAN.md) before simulating these two
[targets](fresh/targets/). Both take a real byte over the pins and return it.
I ranked the four engines by their worst static bound over three corners
and tried the first and last. I used 20 coarse phases and 11 more around
each predicted capture boundary, in both data directions. That's 84
changes per row per corner. I checked bit one at the normal sample time
and timed bits two through eight, when the output was already enabled.

| Slow corner | Static bound | Largest simulated delay | Late at the tighter deadline |
|---|---:|---:|---:|
| JTAG, E0 | 89.105 ns | 87.743 ns | 0/84 at 89 ns |
| JTAG, E3 | 90.877 ns | 89.376 ns | 8/84 at 89 ns |
| Microwire, E0 | 109.105 ns | 107.783 ns | 0/84 at 109 ns |
| Microwire, E3 | 110.877 ns | 109.116 ns | 5/84 at 109 ns |

All 1,008 changes made the original 90 and 110 ns budgets. Actual host
samples were much later, at 1 µs and 500 ns. I chose the tighter deadlines
to force a distinction. The phase model picked the right 13 late changes,
all inside the uncertain window. Those 13 are simulation outcomes on a
deliberately crowded grid. They tell me no failure rate on hardware.

**I missed a whole clock twice.** On E3 at the typical corner, Microwire
bit five at phase 18.781 ns arrived 20.010 ns earlier than predicted in both
directions. The other 334 typical delays were 10 ps early. Slow and fast
matched exactly. The observed jump bracketed my prediction in 11 of 12
cases. That's why `cut` and `perfect_model` are false.

I also looked at the 504 matched E0/E3 pairs. I saved this extra check
after the functional controls, while the timed jobs were running. In 220
pairs both inputs were outside their uncertain windows. Four straddled
the capture boundary, both polarities of both protocols at 18.500 ns in
the slow view. That's where the example above comes from.

## Try a different path

~~~sh
cd experiments/pin-deadlines
python3 -B deadline.py fresh/targets/microwire.hex --entry 42 --end 43 \
    --pins 2 3 --engine 3 --corner slow --deadline-ns 110 --phase-ps 18500
python3 -B deadline.py hx711 --pins 2 3 --return-ns 22
python3 -B deadline.py packed
python3 -B deadline.py spi
python3 -B test_deadline.py
python3 -B spi/test_check.py
~~~

Use word hex and decimal PCs for a custom program. Start at a qualified
`WAIT_PIN` and stop at a data `SHIFT` or a single-bit `OUT` from low.
For an armed `EDGE_SHIFT` use the same PC twice. Supply the physical UIO
numbers in input, output order. The checker assumes valid routing, a
prepared bit, continuous enable, one writer and clean bounded capture.
It doesn't prove the program reached that state.

* **Bound** adds the [longest instruction interval](../build7/certificates/)
  to the input, synchronizer and output timing budget. At 10 ns each way
  it's 100 ns plus 20 ns per extra instruction clock, less the two routed
  setup slacks. I round up to the next ps here. The reader assignment
  table rounds to the nearest ps. A negative margin leaves the question open.
* **Model peak** uses nominal capture and propagation over a whole cycle.
  The [sampled grid](prospect.py) deliberately avoids the exact jump.
  The `--json` output includes both timing calculations in ps.
* **HX711** uses the [four reader images](../reader-assignment/protocol/).
  See [reader assignment](../reader-assignment/) for the separate draw.
* The [packed control](../four-readers/) takes the known A-high, B-low branch at PCs 3, 9,
  10. In [mask 5](../four-readers/three.txt) that costs A two extra
  clocks on RTL, 119 ns against C's 79 ns.

## Why the SPI score changed

The [original 86 words](../spi-replies/) and the [95-word revision](../spi-replies/pilot/)
were already tested. I kept their four requests, four offsets and three
views, a 190 ns half period and a 50 ns minimum for both setup and hold.
I ran both images in the same executable, resetting between them.

| SPI recording | 86 words | 95 words | Least setup, original / revised |
|---|---:|---:|---:|
| Historical | 42/48 | 48/48 | 45.391 / 51.641 ns |
| [Native SDF, 1 ns wrapper](spi_control/results.csv) | 42/48 | 48/48 | 45.391 / 51.641 ns |
| [Wire units adjusted, direct 1 ps caller](spi_units/results.csv) | 46/48 | 48/48 | 45.056 / 51.306 ns |

The [historical check](spi/check.py) also reconstructs the 190 ns
recordings using output delays learned from the old 195 ns frames. The
paired forecasts use route data alone. The wrapper reproduced every
historical MISO transition. The model predicted four passes that the
wrapper missed. I kept that run and
[changed the annotation](spi_units/PLAN.md) without changing the predictions.
The wire-adjusted run matched all 768 setup values and 672 hold values.
The other 96 holds were 10 ps short of prediction. The two remaining
misses were `FF` and `A5` at offset zero in the slow view. For `FF`, bit
five of the reply `F3` gained exactly one clock, from 45.056 to 65.056 ns.
The conditional poll bound of 146.119 ns still exceeds the 140 ns available.
I can't promise that every phase will pass.

The CSV column prefix `corrected_` means the measurement from
that run, including the unsuccessful wrapper attempt. Use the
wire-adjusted row for the comparison with interconnect. The first two
rows are controls for effectively cell-only delays.

## What you can audit

The [main seal](freeze.json), [native SPI seal](spi_control/freeze.json)
and [units seal](spi_units/freeze.json) are the original local records.
Their timestamps have no outside witness. [records.zip](records.zip) holds
the schedules, forecasts, supplementary plan, job receipts, diagnostics,
and raw pins. Original scorers and generators are under `frozen/`.
The two SPI runs share one forecast and command file. [records.py](records.py) maps unchanged inputs
to their copies in this checkout and lists hash-only build files, tools
and executables. In paths and logs I replaced my workspace prefix with
`$WORK`. The archive's `redactions.json` records the old and shared hashes.
The verifier checks the shared bytes. It can't reconstruct the original
path from a digest. All raw pin files retain their original hashes.

To rerun RTL with Icarus and VVP, use a fresh directory from the repo root.

~~~sh
python3 -B experiments/pin-deadlines/replay.py rtl --out build/target-rtl
~~~

To rebuild the routed models and **check a clock wire in the executable**,
use the [physical ZIP](../../docs/current-release.md#get-the-review-package)
and Icarus with interconnect support. Each command below builds a scratch
copy of the timed bench, uses the [guarded runner](../wire-delay/), and
compares all pin records with the saved run. Replace slow with typ or fast
for the other corners. These simulations can take several minutes.

~~~sh
python3 -B experiments/pin-deadlines/replay.py slow --physical "$B7_PHYSICAL" --out build/target-slow
python3 -B experiments/pin-deadlines/replay.py slow --pair spi_units --physical "$B7_PHYSICAL" --out build/crc-slow
~~~

I ran both slow-corner commands on this checkout. The clock wire measured
223 ps rising and 194 ps falling in each. The JTAG and Microwire edge log
and both SPI output traces matched the original wire-inclusive recordings
byte for byte. The SHA-256 prefixes are `06d748f84938`, `a13f0e22ff85` and
`f552fcca4061`, respectively.

[replay.py](replay.py) also accepts the exact archived model inputs for
historical comparisons. Use `--prepare-only` to check their hashes and
show the commands. External models, simulator binaries and PDK files are
omitted. The original jobs predate the in-simulation wire check. A 1 ns
wrapper alone cannot establish that the simulator applied interconnect
delays. For a new run, use the physical ZIP option. It changes only the
outer annotation scope to 1 ps for JTAG and Microwire, and checks both
edges to the first clock buffer in both benches.

These are digital propagation tests on one routed design. The adapter
removed five SRAM timing-check sections and Icarus skipped 3,044 more per
timed run. I haven't measured pad, board or silicon timing or modeled
metastability.
