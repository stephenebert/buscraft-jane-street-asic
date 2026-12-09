# The pulse-plus-UART comparison tied

**We did not demonstrate an autonomous concurrency advantage over Tempo.**
Both implementations produced the requested short pulses and continued UART
without host assistance in all three cases. This falsifies the specific
hypothesis in our [predeclared plan](../plans/short-pulse-comparison-plan.md). We stop
this comparison here and retain the tie.

## What was compared

We replayed public bus traffic from the three
[clean reusable Linux tests](../../short-pulse-clean-dependencies.md#verified-rehearsal)
through unchanged Buscraft RTL and
[pinned Tempo RTL](https://github.com/satyaammu93/jane-street-asic-2026/tree/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator).
Each chip had to recognize the first INTFA read-address ACK, produce the
specified delayed pulse, and transmit repeated `IRQ READY\r\n` at 6.4 us per
UART bit. After arming, the host sent no commands.

Buscraft ran at its qualified 20 MHz setting. Tempo ran at its established
50 MHz simulation setting, using divider 1 and native 40 ns instruction ticks.
The requested times are exactly representable by both. This does not qualify
Tempo's physical timing. Both used two engines, the same physical signal
mapping and only the pulse/UART output permissions.

We wrote the Tempo comparison firmware using its pinned native assembler.
We allowed ordinary optimization, native delays and counters. Its earlier
two-engine recovery monitor was unnecessary for this fixed first-read task.
A shared UART transmitter and byte dispatcher fit the eleven-byte payload
without FIFO refills. This is our implementation on the upstream design,
not a benchmark supplied or endorsed by its author.

## Observed result

| Recorded source case | Requested delay / high time | Buscraft | Tempo | Complete UART frames per chip |
|---|---|---|---|---:|
| Repaired driver, early 1500 us | 10 us / 1500 us | Pass | Pass | 121 |
| Repaired driver, early 1800 us | 10 us / 1800 us | Pass | Pass | 146 |
| Old driver, late 1800 us | 1300 us / 1800 us | Pass | Pass | 163 |

Both produced exactly the requested high durations. Actual ACK-to-rise delays
were about 10.175 / 1300.175 us for Buscraft and 10.090 / 1300.090 us for Tempo,
within the common requested-delay-plus-2-us allowance. These rounded figures
describe these programs and clocks, not a general speed ranking.

All six busy traces matched their own isolated UART reference in output
value, enable and transition time. Each chip transmitted **430 complete UART
frames** across its three busy cases; partial final frames are recorded
separately. The six idle references also served as no-target controls: neither
chip generated a pulse without the qualifying transaction. One common 100 us
idle prelude and the same 1 ps recording convention applied to both.

The independent observer decoded the raw public bus, pulse and UART and bound
every externally supplied input transition to the frozen recording. It rejected
**18 deliberately corrupted copies per busy trace, 108 in total**, including
matching corruption of both UART traces. These test the observer; they are
not additional DUT successes.

The tested program occupancy was:

| Chip | UART words | Pulse words, in case order | Remaining UART / pulse words |
|---|---:|---|---|
| Buscraft, 128 × 16 bits per engine | 101 | 63 / 64 / 70 | 27 / 65, 64, 58 |
| Tempo, 64 × 24 bits per engine | 53 | 59 / 59 / 60 | 11 / 5, 5, 4 |

Our extra instruction capacity remains available, but did not change the
outcome. Different word widths and programs make a simple word-count ranking
misleading. We did not establish minimum firmware sizes, equivalent area,
power, development effort or practical benefit from the unused words.

## What this changes

The reusable test remains useful for checking a driver's declared event
requirements. The original Linux results stay unchanged: the early 1500 us
requirement was unmet, the early 1800 us requirement was met, and the late
old-driver case was observed-only.

This comparison is **open-loop RTL replay**. The recordings originated in real
kernel executions, but no new kernel or peripheral model was coupled to Tempo
here. Matching stimulus capabilities do not prove matching complete Linux
outcomes or developer preference. There are no SDF delays, silicon measurements
or new physical qualification results.

The plan was committed at `944b2f5`; measured sources were frozen at `cd49ea0`.
One separately retained engineering matrix preceded measurement; it also tied.
Recording bindings and observer checks were tightened before measurement.
Neither design's RTL nor our original pulse/UART firmware changed. The Buscraft
release ZIP, RTL and earlier evidence retain their original hashes.

The [result record](../../../results/short_pulse_comparison.json) identifies the
archive and restoration receipt. [Reproduction instructions](../../../experiments/short_pulse_comparison/README.md)
cover both observation re-audit and fresh RTL execution. Our submission's case
rests on its application, implementation and reproducible engineering; this
experiment supplies no claim of superior debugging.
