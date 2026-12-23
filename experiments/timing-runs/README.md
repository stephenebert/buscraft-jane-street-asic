# Which simulations include wire delays?

In a small test on my Icarus 14 build, three wires that should have added
599 ps [added nothing](../wire-delay/). The cell delays were right. On
the routed chip, taking time out of a wire can **lose** a whole clock.
It matters which edge first sees the input.

## What I repeated

| Question | What to check |
|---|---|
| [Did the other engines change a sensor reply?](../matched-reader/) | Same reader clocks, one engine and four, at each of three corners. Compare every change on the data line. |
| [Can all four readers start independently?](../four-readers/) | Look for all 16 start masks in each of the three timed recordings. I kept the original RTL and functional gate controls. |
| [Did the reload disturb the other pins?](../live-reload/timing/) | Compare the two runs at offset zero at each corner. The 64-offset study is separate and uses RTL and functional gates. |
| [Does it matter which engine gets B?](../reader-assignment/) | Four assignments. Compare the original and corrected slow runs on the same words and launch times. |
| [Was a correct SPI checksum early enough?](../pin-deadlines/) | With a 190 ns half period and a 50 ns setup requirement the 86-word program went from 42/48 to 46/48. The 95-word version passed all 48 either way. |

The first three studies now check a clock wire **in every timed executable**.
Here are the rise and fall times in ps from the chip clock port to the
input of the first clock buffer. They agree with that arc in the registered
delay files.

| Fast | Typical | Slow |
|---:|---:|---:|
| 116 / 104 | 156 / 134 | 223 / 194 |

The [15 observations](observations.json) identify the bench, original
adapted input, Icarus-only temporary input and corresponding trace. To
check the saved records with Python, start in the repository root.

~~~sh
python3 -B experiments/timing-runs/verify.py
python3 -B experiments/matched-reader/check.py
python3 -B experiments/four-readers/run.py
python3 -B experiments/live-reload/timing/verify.py
python3 -B experiments/reader-assignment/verify.py
python3 -B experiments/pin-deadlines/verify.py
~~~

The first command checks the recorded clock times and file hashes. The
next five reconstruct the results from pin activity. For a new simulation,
follow the linked experiments with the same [physical kit](../../docs/current-release.md#get-the-review-package).
The first three runners now insert the [clock check](../wire-delay/wire_guard.vh)
into a copy of the bench before compiling. The conversion, if needed,
affects only the interconnect numbers in a disposable copy for this runtime.
The original layout, netlist, delay files, programs and stimulus are unchanged.

The [reader phase sweep](../reader-phase/) also uses the guarded bench.
Its three timed runs vary when the reader launches an edge. They are
separate from the 15 observations above.

I also checked the clock wire in all 24 runs of the [eight original programs](../eight-timing/observations/). That draw used a separate set of inputs. The saved traces include the final quiet interval after the DALI reply.

The assignment and SPI comparisons predate that guard. They have their own
paired controls and independent timing predictions. The new [JTAG and
Microwire study](../pin-deadlines/) used a separate 1 ns annotation scope.
Its recorded output times distinguish the model with wires from the one
with cell delays alone. I [repeated the slow corner](../pin-deadlines/#what-you-can-audit)
for JTAG, Microwire and both SPI programs with the guard. All three pin
files matched byte for byte. Two Microwire transitions at the typical
corner arrived a clock earlier than predicted. Checking one known wire cannot establish that every arc is right.

## How to read earlier results

The [earlier checkout](https://github.com/stephenebert/buscraft-jane-street-asic/tree/68949176f15bc1f8697cce24adffb3d1c0f8ab6b)
preserves the old recordings. I kept the tagged studies and their checksums.
For older 1 ps benches I give credit for **cell propagation only** unless I
have a separate check of the interconnect. This includes the wider SPI
rate sweep, simultaneous buses, SD, CAN, Ethernet, USB, the early bridge
and reload tests and the SPI switching activity used for the delay comparison
in the power estimate. Their original replay commands reproduce the old
procedure. Use the [guarded runner](../wire-delay/) for new direct 1 ps tests.
The original single-reader HX711 sweep uses a separate 1 ns annotation
scope. I did not pool those samples with the new runs.

None of these Icarus runs replaces static timing analysis. The adapter
omits five SRAM timing-check sections and Icarus skips 3,044 sections per
view. The OpenSTA results use extracted parasitics independently. Functional
simulations, the equivalence checks and the layout do not use this Icarus
delay mechanism. Package, pad and board delays in these tests are allowances.
