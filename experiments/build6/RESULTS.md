# Build 6 results

Candidate 03 runs four programs on eight protocol pins at 40 MHz. The
core uses 55.58% of the available area, excluding filler, compared with
25.94% for the two-engine Build 5. Both layouts use 8 × 4 Tiny Tapeout
tiles (1,724.16 × 710.64 µm). Each engine retains 512 instructions.
The shared data store adds 1 KiB. The [placement map](physical/placement.svg)
shows the five SRAMs at their actual DEF coordinates.

## Concurrent firmware

| Test on the final functional gates | Result |
| --- | --- |
| [Sensor and serial bridge](../../examples/build6/README.md) | Seven HX711 words, 14 live SPI requests and 28 UART bytes per run. The checker stayed quiet on healthy words, flagged the first stale B reading once and accepted the next B reading. Four SPI reply samples coincided with the alarm and UART transmission. |
| Broken mailbox | Flipping the high address bit on the UART read corrupted 13 of 14 pairs. The zero byte and its zero CRC still matched. Sensor and SPI outputs were unchanged. |
| [Three buses at once](../../examples/build6/advanced/README.md) | Four byte-identical Build 5 images ran CAN, LIN and SMBus together. The three buses drove low simultaneously for 293 clocks (7.325 µs) in each successful round. The malformed round produced no CAN ACK, no LIN reply and an SMBus command NACK. All three recovered without reload. |

Each of the four captures matched RTL byte for byte. The three-bus
recording spans 452,000 clocks. Seven corrupted recordings were rejected,
including one that preserved all three individual replies but removed their
overlap. The roles and fixed test rates are described in the linked fixtures.
This test deliberately aligns the traffic. It does not establish maximum
throughput or complete implementation of each standard.

## Verification and physical checks

- The public-port bench passed 571,711 clocks on RTL and functional gates.
  Four writers contended for one address in each starting phase. All 512
  words were read by a different engine, then checked after disable and
  reset. Three deliberately removed store interlocks were detected.
- ABC checked 9,700 comparisons and EQY proved all 676 partitions. The
  proof covers 3,072 register bits, 24 external outputs and 460 memory
  inputs. The five memories supply 80 independent symbolic return bits
  shared between the two implementations. Their array internals are
  outside the proof. Both tools detected the same two address bits swapped
  in a negative control.
- All ten local and hosted Tiny Tapeout prechecks passed, including KLayout DRC.
  Routing and antenna violations were zero. The layout matched the
  schematic with SRAM arrays treated as black boxes. All 15 macro supply
  terminals contacted their intended stripes. The final power shapes
  were connected. This says nothing about a particular board's supply quality.
- With [SRAM-example settings](physical/README.md), Magic DRC was disabled.
  Magic extraction reported 118 abstract Metal4 overlaps. An independent
  check found no actual SRAM metal in any flagged box. All 27 populated
  memory mask layers matched the foundry master across the five placements.

## Extracted timing

| View | Worst setup slack | Worst hold slack | HX711 bound |
| --- | ---: | ---: | ---: |
| Fast | +2.826 ns | +0.079 ns | 97.152 ns |
| Typical | +1.921 ns | +0.289 ns | 98.012 ns |
| Slow | +0.318 ns | +0.678 ns | 99.522 ns |

There were no final slew, capacitance or fanout violations. The separate
HX711 bound leaves **0.478 ns** against 100 ns under the existing
synchronizer-cycle assumption and 10 ns external delay each way. The
model cannot guarantee metastability resolution or board timing. The fast
view combines −40 °C logic and −55 °C SRAM. The [virtual bench](bench/README.md)
tests digital pin behavior at selected phases with propagation delays.

### What the simulated reader saw

The alternating-bit program exercised each of 25 pulses at each of
25 clock phases. The reader sampled the pin at 100 ns and again later.
The observed maxima are phase samples. The bounds above include the
static timing budget.

| Propagation view | Last observed transition | Misses at 100 ns | Wrong late samples |
| --- | ---: | ---: | ---: |
| Fast | 95.769 ns | 0 / 625 | 0 / 625 |
| Typical | 96.589 ns | 0 / 625 | 0 / 625 |
| Slow | 98.053 ns | 0 / 625 | 0 / 625 |
| Slow with an extra 10 ns on the return path | 108.053 ns | 225 / 625 | 0 / 625 |

The deliberately late case shows why a later correct byte cannot establish
that the device met its response deadline. All 480 memory output delay
probes matched their extracted values. Each timing view retained 61,048
interconnect and 84,765 IOPATH arcs. Icarus skipped 3,072 standard-cell
timing check sections. The adapter omitted 266 conditional timing checks
per memory. The separate static analysis checks setup and hold.

### Concurrent traffic with extracted delays

All nine runs passed. Each corner included healthy traffic, one stale
sensor reading followed by recovery, and the wrong-mailbox control.
Independent host clocks swept 25 phases. The slowest observed sensor
transition during concurrent traffic was 97.429 ns. All three corners
produced four SPI return samples during the alarm and UART transmission.
Decoding at receiver bit periods of 980, 1,000 and 1,020 ns gave identical
bytes. Each wrong-mailbox run reproduced the 13 expected mismatches.

A [separate timed study](../../examples/build6/advanced/timing/README.md)
ran CAN, LIN and SMBus at six start schedules and three propagation-delay
corners on the hosted layout. All 162 bus outcomes matched expectations.
Every round had all three transactions in flight together for at least
41.4875 µs. These programs use four instruction SRAMs and leave the
shared data SRAM idle.

## Identity and scope

The first route missed setup and the second exceeded electrical limits.
Candidate 03 uses the [reproducible physical repair](physical/README.md).
The [layout workflow](../../.github/workflows/gds.yaml) applies it
automatically. The qualification run (47606329584) reproduced the local
gate netlist byte for byte. GDS timestamps differ between the two runs.
All results here are simulations or implementation checks. There are no
FPGA or silicon measurements. Historical results apply to the original
layout unless a separate replay identifies Build 6.

| Candidate 03 artifact | SHA-256 |
| --- | --- |
| Logical gate netlist | `9176ace2fe91cd1d73ce9142c52b5f1c22fcd08b3d3acf95a4e49a14b2c2f4cb` |
| Hosted GDS | `9bf5cdd869de6a142a79c35ace514aa373b9bd96078a4813f22e1b5b0cd43ffe` |
| Local GDS | `a6a386e17f6cfc468ad674c1f52cb4df29e7c3b1e09ebf96c18f70bc82866f64` |

- [Run locally](README.md)
- [Original criteria](PLAN.md)
