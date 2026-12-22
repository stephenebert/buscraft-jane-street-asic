# What changes when gate delays are included?

In one 12.8 µs SPI window, OpenSTA estimated **12.651 mW** from functional
activity and **12.694 mW** from activity with propagation delays. The increase
was **43.6 µW (+0.345%)**, including 26.8 µW of internal power and 16.8 µW
of switching power. This tests the omission described in the
[Build 7 power study](../build7/power/). It gives no correction factor for
another workload or for silicon.

| Activity supplied to OpenSTA | Total (mW) |
| --- | ---: |
| Recorded SPI sample, reproduced (`baseline`) | 12.650771 |
| Both boundaries moved 5 ns later (`functional`) | 12.650762 |
| Same boundaries, peer inputs replayed at the delayed times (`matched`) | 12.650752 |
| Typical SDF, peer responding to the actual pins (`timed`) | 12.694338 |
| Delayed waveform with selected excursions removed (`filtered`) | 12.662254 |

## What the comparison holds fixed

- The same 59-word image sends `03 AC 70 4D` and receives `5C E2 81 36` on
  the same hosted netlist. The loader verifies every word, reads all four
  received bytes, then checks halt and release. Both full public traces
  match the existing functional and typical-delay references, respectively.
  The power sample covers only the first 640 core clocks of that exchange.
- The original sample begins at 105.580 µs on a falling edge. Delayed clock
  branches are still high then. The four comparison windows run from
  105.585 to 118.385 µs, giving 640 complete periods at 50 MHz. The nearest
  recorded net event inside a cycle was 3.84 ns from a boundary.
- The original peer changes MISO 20 ns after selected pin events. A functional
  edge can put this change exactly on a core rise. Propagation moves it
  several ns later. The two runs then differ at 76 internal wire samples.
  Replaying the delayed host and drive changes at their exact times in the
  functional model removes this discrepancy. All 31,727 bits, including
  unknowns, agree at the initial boundary and at every cycle end in the
  matched comparison. A separate zero-delay control verifies that the SDF
  adaptations alone leave every functional transition unchanged.

## What switched

Count each bit directly under `pins_tb/dut` once. The same event can appear at
many cell pins, so counting all VCD identifiers would overweight fanout.

| Transitions in 640 clocks | Matched functional | Typical SDF |
| --- | ---: | ---: |
| Binary changes including clocks | 871,618 | 912,758 |
| Of these, clock changes on 571 wires | 730,880 | 730,880 |
| Changes involving X or Z, counted separately | 25,798 | 35,730 |

Of the 41,140 additional binary edges, **40,102** occurred on 614 non-clock
wires during cycles in which that bit stayed fully known. In 19,575 cases,
a wire that changed at most once in a functional cycle changed at least
twice in the same cycle with delays. This includes 17,714 simple
out-and-back pulses, with widths from 40 to 4,540 ps and a
median of 380 ps. For example, `_14465_` went low at 7,840 ps and high again at
8,170 ps relative to the shifted start. Other events had three or more edges.
The remaining 1,038 additional binary edges occurred in cycles that also
involved an unknown on that bit.

For a sensitivity check, `filtered` removes excursions on scalar signals
throughout the VCD, including leaf pins. It touches only fully known
multi-edge sequences contained within the core clock's high half. It keeps
the final change for odd edge counts, and leaves vectors and X/Z sequences
alone. Re-reading the VCD confirms 40,102 fewer binary edges on the direct
nets, unchanged X/Z counts and identical settled values. This synthetic
change lowers the estimate by **32.1 µW**. The other 11.5 µW remains in
this control. It would be misleading to attribute the entire 43.6 µW to
glitches.

## Limits and evidence

The typical view uses 1.20 V, 25 °C, nominal extracted wiring, the existing
constraints and five SRAM macros. Icarus uses `-gspecify -ginterconnect -Tmax`
on the registered SDF. For [the switching trace](../timing-runs/) I
count cell delays only. Extracted loads still enter the OpenSTA estimate.
Icarus skips 3,044 timing-check sections, and the
adapter omits five unsupported SRAM check blocks. This is digital propagation
simulation. Pulse attenuation, voltage swing and chip power were not measured.
OpenSTA weights activity using the cell libraries and loads. A percentage
increase in raw edge count has no direct conversion to milliwatts.

All five estimates use the full VCD hierarchy. The converter restores
original instance names and reassembles each SRAM output vector from the
16 delayed scalar pins. The checker requires 94,697 annotated pins, zero
missing, and 100 million clock transitions per second at 50% duty. It
reconciles all 84,194 instance records with each group and global subtotal.

[Results](results.json) include input and waveform hashes, pulse statistics,
power groups and stable sums. VCD hashes start at the version block to
exclude the simulator date. [Cycle counts](cycles.csv) separate binary and
unknown changes. [Instance terms](terms.xz) store the five consecutive
Build 7 binary32 arrays in table order. The offline check replays the counts
and power arithmetic. Regeneration checks raw timing, pin traces and activity.

## Reproduce from the repository root

For the saved evidence, use Python 3.11 or later and its standard library.

```sh
python3 -B -m experiments.power-delays.check
```

For a fresh run, put Icarus 14 (`5591c2dde`) on PATH, set `B7_PHYSICAL`
to the private `Buscraft-physical.zip`, and use a fresh scratch directory.
The runner checks the emitted program against the registered image because
the assembler source has evolved. It verifies both the physical inputs and
the reproduced functional activity by digest.

```sh
work=$(mktemp -d)/spi
python3 -B -m experiments.power-delays.run --run "$work"
diff -u experiments/power-delays/cycles.csv "$work/cycles.csv"
```

The optional power step uses the locally installed Linux arm64 OpenSTA 2.7.0
[image and script](../build7/power/estimate.py) with container networking
disabled. Keep the physical files, VCDs and raw reports in private scratch.

```sh
python3 -B -m experiments.power-delays.run --estimate "$work"
diff -u experiments/power-delays/results.json "$work/results.json"
```

Use `--replay "$work"` to rebuild the samples from raw VCDs and
`--collect "$work"` to check existing OpenSTA logs without starting Docker.
