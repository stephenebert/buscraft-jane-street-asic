# Which responses have a timing bound?

The HX711 has a **conditional 86.237 ns bound** against its 100 ns deadline.
The SPI CRC target illustrates the difference between passing a test and
proving a deadline. It met 50 ns of setup in all 48 trials at a 195 ns half
period. Our conservative calculation allows a 159.227 ns response, leaving
only 35.773 ns for setup. At 190 ns, six of the 48 trials failed in the
original run. I [repeated that test with wire delays](../../pin-deadlines/#why-the-spi-score-changed)
and two still failed.

These are 41 selected instruction intervals in 15 loaded images. They cover
one or more operations per timed role in the opening table, including the
separate HX711 study and the slow-only USB device. A bound on one operation
does not establish the maximum speed or correctness of a protocol.

## Reproduce offline

Run from the repository root with Python 3.9 or newer. Both commands use
the standard library and the included assembler and test model.

```sh
python3 -B -m experiments.build7.certificates.verify
python3 -B -m unittest experiments.build7.certificates.test_intervals
```

The verifier recomputes the [intervals and measurements](../../../results/build7/certificates/intervals.json)
and rejects changes to the [pinned inputs](../../../results/build7/certificates/inputs.json)
or results. Add the `--write` option to regenerate the results file. Tests
compare cycle counts with the independent Buscraft interpreter over four slot
phases and exercise failures including swapped firmware, an unsafe bound,
a missing corner, an unarmed edge, an indefinite wait and a nonterminating
branch.

## What the intervals mean

Ticks run from the qualifying instruction to the endpoint instruction at
50 MHz. Bounds are rounded up to 0.001 ns. Observations are maxima among
the specified samples from earlier simulations, before I [checked an
internal wire](../../timing-runs/). The bounds use static timing and
do not depend on that simulator.
The JSON separates all three corners and records the sample counts.

| Operation | Execution ticks | Upper limit (ns) | Largest sample (ns) |
| --- | ---: | ---: | ---: |
| HX711 armed clock rise to data, four sites | 0 | 86.237 | 84.944 |
| SPI chip select low, modes 0 and 2 | 661–664 | 13,299.614 | 13,239.920 |
| SPI chip select low, modes 1 and 3 | 662–665 | 13,319.614 | 13,299.920 |
| SPI CRC falling clock to changed MISO | 2 plus polling | 159.227 | 143.289 |
| I²C first SCL fall to next fall, ordinary bit | 125 | 2,519.614 | 2,500.000 |
| I²C peer release to next SCL fall, stretched read | 53 | 1,159.227 | 1,117.000 |
| CAN TXD acknowledgement width, either site | 300–303 | 6,079.614 | 6,039.880 |
| LIN identifier start to first reply, 92 hex | 26,062 | 521,339.227 | 521,304.495 |
| LIN identifier start to first reply, 61 hex | 26,063 | 521,359.227 | 521,307.620 |
| SMBus read-address ACK fall to first data drive | 3 | 159.227 | 114.560 |
| SD CMD8 eighth padding clock fall to first R7 bit | 3 | 159.227 | 114.945 |
| USB DATA0 last input fall to first SYNC | 19 | 479.227 | 434.440 |
| USB DATA0 same input to start of end-of-packet | 1,352–1,484 | 29,779.227 | 28,415.640 |
| PXX1 last input fall to opening flag | 5,403–5,406 | 108,219.227 | 108,114.740 |
| PXX1 same input to closing flag’s last rise | 137,803–310,750 | 6,215,099.227 | 3,284,114.440 |
| USB device GO to D+ enable, ten valid reply indices | 21–24 | 579.227 | 500.460 (slow only) |

**UART receive** samples eight bits and the stop level at ticks 3, 6, 8,
11, 13, 16, 18, 21 and 23 after recognizing the start. For the tested
49,020, 50,000 and 51,020 ps bit periods, allowing a full tick of initial
phase leaves at least 820 ps after opening and 1,180 ps before closing.
This is ideal arithmetic assuming constant synchronization delay and no
jitter. The 861 timed frame outcomes do not measure internal sampling
instants. At 48,000 or 52,000 ps the ideal calculation already loses a
guarantee for some phases.

**SPI** takes 20 ticks between leading edges within each byte and 23–26
across bytes when all slot phases are allowed. On the target, assume the
two-instruction poll is running before the fall and CS stays low. The
worst phase adds one tick before the qualifying poll. The 132 observed
changes at the 195 ns setting exclude bits that repeated the prior value.
A 145 ns response would be needed to guarantee the tested setup.

**PXX1** assumes the queue and word 22 belong to the transmitter.
Firmware clears this byte counter and increments it after each group of
eight bits. The checker joins 18 groups through the closing delimiter.
It conservatively allows an extra stuffed bit at every bit and forgets
the grant phase between segments. The input transfer and rearming for a
new frame are outside this interval.

## Assumptions and limits

[The analyzer](analyze.py) validates actual 16-bit words and builds a graph
over the nine-bit program counter, loop count and cycles to the next SRAM
slot. It explores both outcomes unless a [declared condition](windows.py)
selects one. It rejects reachable cycles, stops, traps, pauses, watchdog
updates and further external waits. Entry at a wait means its synchronized
condition has just matched. A stretched clock can stay low indefinitely.
LIN requires a valid start, stop and identifier. The USB device window
starts after the other engines have prepared the reply and raised GO.
It excludes packet decoding and complete host-to-device turnaround.

Assume a valid running image, fixed routes and clock, no reset, STOP,
watchdog expiry or contention, and completion of the 512-clock SRAM clear.
Instruction fetch overlaps execution. WAIT n costs n + 1 clocks. A store
takes one to four clocks and a load two to five, including the return.
The slot advances on every clock. All four starting phases are considered.

For an external input, allow one clock of phase and two more from capture
through the synchronizer to instruction execution. A late capture or
metastability is outside this model. One additional tick pushes the HX711
bound past 100 ns. The [HX711 endpoint audit](../timing_audit/README.md)
provides the input and output setup slacks separately. Each leg costs
20 ns minus its slack. Other paths conservatively use the worst full-chip
setup slack in the same [10 ns I/O screen](../../../results/build7/hx711-bound.json)
for each constrained leg. The slow view allows 19.613033 ns per leg,
including the external allowance. For an output width only the last
edge receives that allowance, assuming nonnegative initial propagation.
These are conditional engineering bounds. Only HX711 has the separate
register-by-register audit. Output widths are upper limits and cannot
prove minimum setup, hold or pulse width.

The six functional-only rows in the opening table have no new delay
claims. The CAN interval excludes arbitration and the time to detect a
valid frame. The USB device has no fast or typical sampled comparison.
None of these simulations measures a board or silicon.

## Evidence origin

The baseline is commit `5b0fc016690d98e8e50666a972ed0552d896818a`.
The timing screen identifies hosted run 47674780883 and the same final
netlist as the routed simulations. The [layout comparison](../../../results/build7/comparison.json)
documents the local and hosted files. This analysis reuses the recorded
SDF simulations, including their behavioral SRAM models and unsupported
timing checks. It does not run synthesis, routing, OpenSTA or a simulator.

[The extra archive](../../../results/build7/certificates/prior-captures.zip)
contains the prior CRC boundary captures and checks, the SD captures and
receipts, the concurrent clean schedule and UART input and outcome records.
The UART input copy omits the local compiler command. Its original hash
in the outcomes refers to the unabridged file. The two adjacent hex files
are the historical CRC target and 20 Mbaud receiver images. Other images
are assembled in place or read directly from the HX711 fixture. Every
image is matched to a recorded firmware hash. [The reader](evidence.py)
extracts selected transitions from the captures. HX711 extrema and CAN ACK
offsets come from the existing receipts. No observation sets a static bound.
