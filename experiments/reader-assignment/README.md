# What did it cost to give B a different engine?

The first reading on B was `0xC2CFEE`. In the slow gate simulation
my HX711 reader got `0x42CFEE`. It sampled at 100 ns. The first bit
arrived at 100.412 ns with 22 ns on the return wire.

Before I drew that word I had picked a swap. I exchanged the engines on
A and B and left all eight wires alone. That same bit arrived at 80.298 ns.

## Check that bit

Run from the repository root with Python 3.9 or newer. The standard
library and this checkout are enough.

~~~sh
python3 -B experiments/reader-assignment/verify.py
~~~

Or open [captures.zip](captures.zip). In `input.txt`, after the source lets
go of UIO3, find the first rising edge on UIO2. Its time is 3,154,138,500 ps.
In `wire/slow-0123/edges.txt`, UIO3 rises at 3,154,216,912 ps. Subtract and
add 22,000 ps for the return wire. The 10 ns trip into the chip is already
in the trace. Repeat with `wire/slow-1023/edges.txt` and the pin changes at
3,154,196,798 ps.

Input rows after the count give time in ps, host value and drive mask.
Output rows give time, output enable and value. Pin fields are hex.

## Which swap?

Read the digits as engines for A through D. I ranked
[all 24 assignments](protocol/rank.json) by the largest conditional bound
over four readers and three timing views. That bound is 100 ns less the
[input and output setup slack](../pin-deadlines/routes/routes.json) at
10 ns each way. B set the limit. For each distinct bound I picked the
fewest moves from `0123`, breaking ties in lexical order.

I predicted the **order of the four peak delays** on a sweep of data
changes. Here are the results with wire delays included, slow cells,
nominal interconnect and a 22 ns return.

| Engines | Static bound at 10 ns return | Sweep peak at 22 ns | Fresh words wrong / 128 | Sweep bits late / 3,072 | Busy late / 256 |
|---|---:|---:|---:|---:|---:|
| 1023, swap A and B | 89.104 ns | 99.779 ns | 0 | 0 | 0 |
| 0213 | 90.519 ns | 100.948 ns | 9 | 155 | 0 |
| 0123, original | 90.605 ns | 101.063 ns | 17 | 180 | 5 |
| 0321, worst pick | 90.876 ns | 101.115 ns | 17 | 188 | 5 |

The order held. The last two tied on fresh words and differed by 52 ps
at the peak. Every miss was on B. The swap saved 1.284 ns at the peak
and cost A 0.735 ns. A still finished in 97.800 ns.

## What the readers saw

The [bench](protocol/readers.sv) installed and read back four 401-word
[programs](protocol/firmware.py). Only the pin assignment varied. Each
engine recorded 64 readings from a simulated source. After release the
host supplied clocks alone, pausing B for a millisecond after pulse eight
of reading six.

* The first 32 words per reader were fresh 24-bit values. I shuffled the
  clocks in blocks of 20 phases.
* The other 32 were `0xAAAAAA`. They forced each data transition once per
  polarity at each of 384 phases per reader. The step was 200 ps from
  0.2 to 16.8 ns and 10 ps from 17.00 to 19.99 ns. The four installations
  missed 0, 32, 32 and 32 of these 128 words. This uneven grid deliberately
  concentrates difficult edges. I keep those counts separate.
* Pulse 25 signals busy. I counted it separately across both halves.

The [scorer](scorer.py) and [second decoder](independent/decode.py) agreed.
Functional gates matched RTL on every driven transition. I applied three
return delays per record without feedback. All 16 runs passed at 10 and
20 ns. At 22 ns every sample just before a fall was still correct.

## Why there are two sets of slow runs

On my Icarus 14 build [two cells and three wires](../wire-delay/README.md)
took 160 ps, exactly the time for the cells alone. I kept those first
four runs as `original`. Their peaks in table order were 99.650, 100.800,
100.900 and 100.940 ns. They missed 0, 14, 17 and 9 fresh words. For
`wire` I repeated them with the same executable, inputs and scorer,
changing only the wire delay numbers to the units this runtime used.

I also [predicted](records/units.json) where B would take an extra
20 ns clock and how long its output path would take. With wires, the
first register took the later clock between phases 18.180 and 18.190 ns
on engine 1, and 19.300 and 19.310 ns on engine 0. Phase starts at the
falling core edge. At exact ties I used the observed capture cycle for
this comparison alone. On the sweep the arc sums matched B except for
falling data on engine 1. All 384 falls came 10 ps early.

The first bit launched at 18.500 ns. That puts its clock inside engine 1’s
setup and hold window. I can’t say which cycle silicon would take. On
engine 3 the same clock falls outside the window and the bit still takes
100.184 ns in simulation. [The results](results.json) give register and
pin times for all four choices.

The 221 ps margin belongs to this grid. Adding 12 ns to even the best
static bound puts it over 100 ns. I simulated propagation at one corner.
The adapter omitted five SRAM timing-check sections and Icarus skipped
3,044 timing checks per timed run. There is no model of metastability
or measurement on a board here.

## What was fixed before the draw

I had already tried the 22 ns stress point in a pilot. The [rules](protocol/RULES.md),
rank, images and scoring code were [locked locally](records/lock.json)
before one [OS draw](records/seed.json) for new words and schedules.
The later [wire control](records/PLAN.md) reused that draw. I made the
per-edge predictions before the repeat. The timestamps have no outside witness.

[verify.py](verify.py) checks the three receipts, rebuilds the programs and
schedule, then grades all 16 runs against [results.json](results.json).
Add `--csv changes.csv` to write all 24,576 sweep observations to a new file.
The original verifier is preserved as `scorer.py`. Pin and probe files
are unchanged. I removed the directory prefix from commands and logs.
Each `paths.json` gives both hashes. The locks retain digests for omitted
pilot files, tool inputs and executables.

To rerun one installation with Icarus, use a new output directory. The
second example needs the [physical ZIP](../../docs/current-release.md#get-the-review-package)
and checks a routed clock wire inside the simulator. Use `--view gates` with
the same ZIP for functional gates. Each replay compares every driven
transition with the saved capture.

~~~sh
python3 -B experiments/reader-assignment/replay.py --mapping 1023 --out build/swap-rtl
python3 -B experiments/reader-assignment/replay.py --mapping 0123 --view slow --physical "$B7_PHYSICAL" --out build/identity-slow
~~~
