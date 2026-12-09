# Does the pulse test leave a useful engine for UART?

This plan is declared before the measured comparison. It preserves flex-v3
and the three clean-checkout short-pulse results. The first gate asks whether
an independently programmed, capable alternative can generate the requested
transaction-relative pulse while continuously transmitting UART. A qualified
tie ends this gate; it is not a reason to weaken the alternative or select
harder cases after seeing the outcome.

## Why this comparison

The previous [Tempo comparison](../notes/robust-trigger-review.md) tied on 112 trigger
recognition cases and 84 native-handler cases per implementation. Our tested
program used one engine; Tempo used two and responded faster. Those particular
programs do not establish the minimum engine count for this simpler pulse
task. The [live-debugging pilot](../notes/live-debugging-pilot-review.md) and
CLI/API operational pilot also tied.
None of those results is replaced by this experiment.

The hypothesis at this gate is narrow: **our complete pulse-plus-UART workload
has a concurrency advantage over the tested capable alternative.** If Tempo
meets all three common contracts, that hypothesis is falsified for these
cases. Smaller files, fewer commands or shorter programs alone cannot satisfy
the hypothesis.

## Fixed inputs and implementations

Use the qualified public SDA/SCL observations from
[the clean reusable result](../../../results/short_pulse_clean.json), retained in
`results/short_pulse_clean_evidence.tar.gz` (SHA-256
`59b0afd3ca931fa7536077a9d26328cef5734b6508f67e53133d96638bd59338`).
Extract the same armed observation interval for both implementations, preserving
all relative input transition times. A common time translation is permitted;
rescaling time, dropping inconvenient traffic or injecting recorded pulse
outputs is not. Decode the anchor from the actual replayed public bus.

| Source case | Delay after ACK | Pulse width |
|---|---:|---:|
| `complete_fix/required-1500us` | 10 us | 1500 us |
| `complete_fix/required-1800us` | 10 us | 1800 us |
| `old/observe-late-1800us` | 1300 us | 1800 us |

The original Linux results remain respectively unmet, met and observed-only.
Those labels identify the source recordings; they are not outcomes produced
by this open-loop replay.

Our arm uses the unchanged flex-v3 RTL from baseline
`39baefd6d366a2acd9d109141b951e8599530738`, at 20 MHz, and the existing
[pulse and UART generators](../../../experiments/short_pulse_linux/program.py).
The alternative uses unchanged Tempo RTL and its native assembler at commit
`65e0a742c1f91ac730c137afea5e154287267d67`, with the established 50 MHz
simulation setting. The checked-in
[source lock](../../../experiments/robust_trigger/source-lock.json) identifies the
upstream RTL, assembler, license and exact file hashes. The
[source preparation utility](../../../experiments/robust_trigger/prepare_sources.py)
and [earlier Tempo program](../../../experiments/robust_trigger/tempo_program.py)
provide provenance and implementation references, not a mandatory algorithm.
The clock setting is not physical timing qualification of Tempo.

Both arms may use both engines and all native delays, counters, loops, routing,
events and ordinary firmware optimizations. Tempo need not retain the old
two-engine recovery monitor: unrelated-traffic recovery is not newly required
by this gate. Give both arms the same available signal mapping and output
ownership. Load through their actual public host interfaces. After arming,
neither arm may receive host assistance to schedule pulse edges or UART bytes.
Only stimulus playback, clock generation and observation continue.

## Common acceptance contract

1. Independently decode the first qualifying INTFA read-address ACK falling
   edge. Require exactly one pulse with its rising edge between the requested
   delay and that delay plus 2 us. Require the requested high duration exactly
   in the common picosecond record. The requested values are representable on
   both clocks; do not require Tempo to use our instruction encoding or
   recognition latency.
2. Enable only the assigned pulse and UART outputs. Never drive SDA, SCL, IRQ
   or another unowned output. Retain and inspect output enables as well as
   output values. Any recorder settling convention must be fixed and applied
   equally before measured execution.
3. Enable UART within 2 us of the final loader arm-request transition, then
   retain its output enable continuously. The first UART frame starts after
   that transition and within one bit period (6.4 us) of enabling the output.
   Transmit repeated `b'IRQ READY\r\n'`, 8-N-1, with 6.4 us
   start/data bit periods and at least one 6.4 us stop bit. To exclude a nominally repeating
   but mostly idle transmitter, permit at most one additional bit period of
   idle between frames. Decode every complete frame across the retained
   interval; account separately for a truncated final frame.
4. For each arm and source case, compare the entire concurrent UART output
   and enable trace with an isolated run of that arm's same UART firmware for
   the same duration. The isolated run loads and arms both engines with the
   same programs and timing, but holds SDA/SCL idle, providing a no-target
   control. Align only one recorded public arming epoch per arm: the final
   loader arm-request transition. No omitted intervals or local realignment
   may hide interference. The two chips need not share absolute UART phase
   or identical native loop overhead.

Use an arm-neutral observer for these contracts. Keep loading, program identity
and architecture-specific provenance checks separate. The existing
`audit_recipe.py` requires flex-v3-specific routing and firmware and therefore
cannot, unchanged, score Tempo fairly.

## Execution and stopping rule

Before measurement, save this plan, the case inventory, extracted stimulus
hashes, complete source hashes, runtime identity, clock epochs, observation
intervals, both program images and observer implementation in a new declaration.
Retain engineering preflights and corrections separately; they are not measured
successes. Fix any apparatus error before the freeze. A material change after
measurement starts requires a new declared version with the original attempts
retained, not overwritten.

Run all three cases on both chips, with their isolated UART references. Report
every contract result, actual pulse delay and width, UART decoding and trace
comparison, and any failure. Record instruction bits, occupied engines,
remaining program capacity and inter-frame gaps as secondary observations.
They describe these implementations, not optimal programs or equivalent
fabricated area, power or cost.

A qualified three-case tie stops this gate with **no demonstrated concurrency
advantage**. Baseline integration trouble or an uncorrected firmware mistake
is inconclusive, not a win. A claimed capability limitation requires a concrete
source-grounded explanation after allowing normal baseline optimization. Our
own contract failure prevents a favorable result. Do not substitute a secondary
metric for a tied primary result or infer full Linux equivalence from replay.

An idle/no-target replay and copied-trace observer controls may test false
triggers, missing edges, wrong pulse width, changed SDA/SCL, illegal output
enables, corrupt UART and omitted observation intervals. These are apparatus
checks, kept separate from the three measured application cases. They cannot
add favorable comparison cases after the fact.

## Preservation and interpretation

Store all new work separately. Check baseline RTL and release ZIP hashes,
the original recipes and both old and clean reusable evidence before and
afterward. Keep the repository private. No circuit revision, physical setup,
new Linux result or external publication is part of this gate.

The replay uses traffic recorded from actual earlier Linux runs, but does not
close the loop through a newly running kernel or peripheral. It demonstrates
only the declared digital stimulus and concurrent UART behavior on those
inputs. It adds no SDF delays, silicon measurements, human productivity or
preference evidence, universal uniqueness claim, overall competitor ranking,
or estimate of Jane Street selection odds.
