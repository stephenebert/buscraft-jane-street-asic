# Does running the other engines move an HX711 bit?

I ran the same reader twice at each routed delay corner. First the
sensor ran alone. Then I enabled the word checker and both halves of
the SPI-to-UART bridge. **All 107 transitions on the data line reached
the reader at the same times within each pair**, including the ready
signals and the deliberately late bits. The recorder resolves 1 ps.

I timed each round trip from the reader’s rising clock edge until the
reader saw the data change. A repeated bit must still be correct at
100 ns, but it produces no edge to time.

| Routed corner | Latest change, sensor alone | Latest change, all four | Changes during SPI and UART | Late bits with 25 ns extra |
|---|---:|---:|---:|---:|
| Fast | 81.619 ns | 81.619 ns | 61 of 87 | 2 of 24 |
| Typical | 82.617 ns | 82.617 ns | 61 of 87 | 2 of 24 |
| Slow | 84.412 ns | 84.412 ns | 61 of 87 | 2 of 24 |

Six frames per run used the intended wire delays. All 144 data bits
were right at 100 ns. Of these, 87 required a transition. I counted
a change as concurrent only when the whole trip fell inside an SPI
selection with MISO enabled and a UART byte. The table excludes the
channel-selection pulses. Its final column covers a separate frame
with 24 bits, seven changing.

The latest in-budget change came on frame 1, bit 7 during SPI and
UART traffic. At the slow corner the trip took 9.688 ns outbound,
64.724 ns in the chip and 10 ns back, or 84.412 ns in total.

Now take frame 6, bit 15 at the same corner. The clock spent 34.545 ns
on the way in. The chip took 61.125 ns to respond and the return took
10 ns. At 100 ns the reader still saw 0. It saw the expected 1 at
105.670 ns in both runs.

## What changed between runs?

The [fixture](reader.sv) loads the same [four programs](../../examples/build7/bridge/firmware.py)
and changes three loader commands from stop to run. Engine 0 starts
last either way. The host sends 55 requests using a 1 MHz SPI clock
and a 4 µs gap between selections. With four engines running, all 55
replies carried the right CRC and all 110 UART bytes arrived in order.

The seven frames have 25, 25, 26, 26, 26, 25 and 25 pulses.
In frame 4 the sensor substitutes channel A’s word (`923456` hex) for
B’s (`61C387` hex). Five SPI reply samples fall inside both the alarm
pulse and a UART byte. Frame 5 delivers B. Frame 6 adds 25 ns to each
incoming edge. Frame 7 restores the original delay range without a
reset. Conversion waits are shortened.

The reader starts a frame every 170 µs. Each period is 5.0008 µs,
high for 2.5 µs, before adding ±2 ns of bounded jitter per edge.
Clock edges take 6–10 ns to reach the chip, or 31–35 ns in frame 6.
The return takes 10 ns. The core period is 20.002 ns with a repeating
eight-cycle variation of up to ±0.2 ns. All six runs have identical
launch times, input arrivals and 61,494 core rising edges during capture.

## Check the recordings

From the repository root, Python 3.11 or later and its standard library
are enough.

~~~sh
python3 -B experiments/matched-reader/check.py
~~~

The [checker](check.py) decodes the [recordings](captures.zip) and
recomputes the [results and SHA-256 digests](results.json). It checks
every DOUT transition, the host stimulus, alarm, MISO ownership, SPI
CRCs and UART frames. The UART edge tolerance is 10 ns. I leave that
margin at the end of each byte when counting overlap. Even the late
bits were correct 1 ps before the falling clock edge.

In memory the checker moves one return to 100 ns and then 100.001 ns.
Only the first passes. It also shifts an on-time change by 1 ps at both
ends of the return wire. The bit still reads correctly but the pair
no longer matches.

Each row of `events.txt` starts with elapsed picoseconds. C marks a core
rise, R the reader clock, D the returned data and E the end. P gives
host levels, chip outputs and output enables in hex. Resolve each
enabled bit from the chip and each other bit from the host. Pins 0 and
1 carry clock and data at the chip.

## Repeat the simulations

Use the [physical kit](../../docs/current-release.md#get-the-review-package),
Icarus Verilog 14 with interconnect support and a fresh output directory.
The six timed jobs can take several minutes apiece.

~~~sh
python3 -B experiments/matched-reader/replay.py \
  --physical /path/to/Buscraft-physical.zip --out build/matched-reader --jobs 2
~~~

The [runner](replay.py) checks the kit, restores the registered SDF date
on temporary copies and checks original and adapted files against the
[delay inventory](../../results/build7/census/delay-inputs.json). It
uses nominal parasitics and maximum delay tuples. I repeated all six runs
with a [check on the first clock wire](../timing-runs/). At the slow corner,
including internal wire delays moved the peak from 84.078 to 84.412 ns. The adapter removes
five SRAM timing-check sections and Icarus skips 3,044 more per run.

This is one digital schedule. The comparison cannot establish a worst
case or measure metastability, supply noise, electrical loading or timing
on a physical board.
