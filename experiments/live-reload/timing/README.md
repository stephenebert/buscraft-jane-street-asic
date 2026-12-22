# What happened between clock edges?

Sampling once per clock can miss a short pulse. I repeated the
[reload test](../README.md) at offset zero with the three sets of
propagation delays from the routed design. Each run starts from reset,
loads all four programs and records 4.482 ms of traffic. In the control,
engine 0 stays in I²C mode after the two initial writes. In the other
run it switches to Modbus and back.

**All 6,882 changes on the other three engines' outputs had the same
timestamps as in the control at each corner.** I counted 634 changes
in the level of MISO, 280 in its enable, 4,438 on the marker and 1,530
on UART TX. The 5,390 changes the host made on MOSI, clock and chip
select also matched. I counted each wire separately, even if two
changed together.

I repeated the six runs with a [check on the first clock wire](../../timing-runs/).
The marker still matched within each pair. Its delay after a rising core
edge changed with the corner.

| SDF corner | Marker delay |
|---|---:|
| Fast, 1.32 V, −40 °C | 2.160–2.251 ns |
| Typical, 1.20 V, 25 °C | 3.237–3.338 ns |
| Slow, 1.08 V, 125 °C | 5.153–5.323 ns |

The [wrapper](timed.sv) timestamps changes to the eight resolved pads and
eight enables. The [checker](verify.py) compares the ordered changes on
pins 2–7 and their enables within each corner. It also reconstructs the
224,100 rising-edge samples from each event log. They matched both the
clocked recording and the zero-offset [RTL trace](../captures.zip),
including pins 0 and 1. The [bus decoders](../check.py) check the traffic.

I shifted one marker edge by 1 ps in a copy of each reload trace. In
another copy I inverted the MISO enable for 1 ps. Both changes escaped
the clocked samples. The event comparison caught both. Here 1 ps is the
resolution of the recorder. The simulation cannot establish that a real
pad would pass a pulse that short.

## Check the recordings

From the repository root, Python's standard library is enough.

~~~sh
python3 -B experiments/live-reload/timing/verify.py
~~~

The [ZIP](captures.zip) has one folder per corner and run. In `edges.txt`
each row gives elapsed picoseconds, binary pad levels and binary enables,
with pin 0 on the right. In `pins.bin` each rising edge contributes a pad
byte and an enable byte. The log ends at the completion message.
[results.json](results.json) records the input and capture digests.

## Repeat the simulations

Use the [physical kit](../../../docs/current-release.md#get-the-review-package)
and Icarus with interconnect support. I used version 14. Choose a fresh
output directory. Increase `--jobs` to run up to six simulations at once.
Each took about 24 minutes here, including loading the delays.

~~~sh
python3 -B experiments/live-reload/timing/replay.py \
  --physical /path/to/Buscraft-physical.zip --out build/live-reload-timing --jobs 2
~~~

The [runner](replay.py) checks the physical ZIP, qualification packet, loader
and firmware. It restores the registered SDF date header on temporary
copies and uses the [existing adapter](../../build6/bench/views.py) to
rename escaped instances and expose scalar SRAM outputs. Original and
adapted hashes must match the [delay inventory](../../../results/build7/census/delay-inputs.json).
Each view keeps 62,854 interconnect and 87,969 cell delay paths. It uses
nominal extracted RC and the maximum field of each delay triplet.

The adapter omits five SRAM timing-check sections. Icarus skips 3,044
more per run. The checker requires those diagnostics for the right SDF
file. This tests simulated digital propagation on one schedule. It does
not check setup or hold, model board wiring or measure a physical chip.
