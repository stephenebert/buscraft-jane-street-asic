# Firmware workflow comparison result

September 25, 2026. **A conventional producer matched the bounded workflow
when both sides were supplied the same timing machinery and independent replay
consumer.** Retire automatic firmware-evidence refresh plus portable replay
alone as the originality lead. Keep the working implementation and its previous
validation results. This comparison does not resolve originality of the timing
reasoning, instruction set or overall architecture.

## What was fixed before execution

Commit `7f528357f6bdefda52d7038c15fd6aebaab53a55` froze the
[plan](../plans/workflow-comparison-plan.md) and
[four exact contracts](../../../experiments/workflow_comparison_contracts.json).
Commit `c79aee2190d4409dedc78dbfc0f3d47ec5ec9fe9` froze all four new
implementation files before the first analysis or simulation. The first full
run passed; no program, contract or implementation repair followed measurement.
The report (`results/workflow_comparison.json`, not included) records source and artifact
hashes, comparisons, raw-evidence references and both negative-control results
for each producer.

A separate read-only audit verifies all 20 frozen source hashes, 140 retained
artifact hashes and ten copied consumer-tree source hashes. It confirms the
case totals, all overlapping measurements, XML outcomes and execution guards
without rerunning the model or simulations.

These are previously studied images, not independently submitted firmware or
newly discovered defects. SPI swaps words 13 and 14 of its 22-word image. UART
changes words 4, 8 and 10 of its 16-word image. Within each pair, only the
firmware array changes; names, requirements and input families stay identical.
No RTL, physical configuration or production verification code was changed.

## Conventional construction and shared costs

The [new conventional producer](../../../tools/conventional_timing_workflow.py)
enumerates the declared input family, checks requirements, aggregates timing
rows and serializes every representative with its exact program and predicted
observations. Its contract validation, verdicts, aggregation and JSON export
are separate from the candidate analyzer. It does not call the candidate's
analysis, witness selection or bundle producer.

It receives the existing instruction interpreter, SPI/UART waveform models,
phase partition and affine bounds. These are substantial shared dependencies.
This is a comparison of orchestration around that machinery, not an independent
implementation of the complete timing method. Both formats also receive the
same newly written [detached consumer](../../../tools/replay_workflow_export.py) and
[pin fixture](../../../test/test_workflow_comparison_replay.py).

[UPPAAL Yggdrasil](https://docs.uppaal.org/gui-reference/yggdrasil/) provides
primary-source precedent for turning model traces into executable tests with
user-defined backend code. [pioemu](https://github.com/NathanY3G/rp2040-pio-emulator)
provides executable instruction words, state iteration and cycle-counted tests.
This experiment implements a conventional Python construction; it is not a
benchmark of either product or proof that their unmodified distributions supply
our whole workflow.

Setup work includes the 263-line producer, 465-line shared consumer, 82-line
shared replay fixture and 289-line experiment runner, all counted including
comments and blanks at the frozen implementation revision. Source lengths
identify the implementation scope; they do not measure effort. Both producers
then handled the two firmware changes with **zero per-revision code edits**.
Model, adapter, fixture and wrapper hashes remained unchanged throughout.

## Recorded results

Both producers match on every row's decision, failure counts and SPI timing
infima. Full baseline pin measurements reconstruct those same row conclusions
using the explicitly shared phase reasoning.

| Image | Conventional RTL cases | Candidate RTL cases | Operating rows that pass |
| --- | ---: | ---: | --- |
| SPI original | 32 | 9 | low=5; low=4 has seven setup failures |
| SPI reordered | 32 | 16 | low=4 and low=5 |
| UART original | 224 | 105 | periods 497 and 520; period 480 has 12 data failures |
| UART checked revision | 224 | 112 | periods 480, 497 and 520 |
| Total | **512** | **242** | All ten row comparisons agree |

SPI uses high=5 core clocks and declared 50 ns setup/hold requirements. UART
periods are in 3125 ps units. Eight fixed payloads are tested. These are the
synthetic verification contracts in the declaration, not an attempt to revive
the rejected STM32 failure story.

Every exported case matches its fresh pin observations, including expected
failures. The two independent simulator runs also agree on all observations
for their common case identities. Candidate selection reduces the replay set;
this experiment neither measures a speed ratio nor establishes equal assurance
from the smaller set. Its earlier runtime and portability records retain their
original workloads and qualifications.

## Detached replay and controls

Each replay runs in a fresh subprocess from a copied tree containing the RTL,
public-pin schedulers, loader fixture and consumer. Timing-model and producer
modules and the experiment declaration are absent. An import blocker forbids
model/analyzer imports. The unused reference constructor and firmware generator
in the shared fixture are replaced with traps; every simulator report records
active guards and zero forbidden execution attempts.

Both producers pass the two predeclared controls:

- The original SPI artifact is rejected before simulation when the revised
  SPI contract digest is requested. This check belongs to the **new common
  consumer plus the external requested identity**. It is not a demonstrated
  capability of the original candidate `--replay-only` API, which does not take
  that additional request argument.
- Raising the first exported SPI case's first expected setup duration by one
  unit, with internal hashes recomputed, produces exactly the expected pin
  discrepancy. Candidate expected/actual values are 1225/1224 units; conventional
  values are 1233/1232. Different first cases are permitted. Each discrepancy
  is 3125 ps. All other observations remain unchanged.

There are eight passing primary simulation suites, two intentionally failing
prediction-control suites and two stale-identity rejections without simulation.
The primary suites replay 754 cases; the prediction controls replay another
41. This demonstrates consistency checking, not cryptographic authenticity or
a proof of operating-envelope completeness inside the detached consumer.

## Reproduction and boundary of the decision

Using the native dependencies in the [demo instructions](../../../demo/timing/README.md):

```sh
.venv/bin/python tools/check_workflow_comparison.py --output build/workflow-comparison/new-run
```

Use a new directory and committed, unchanged implementation files. The runner
refuses existing output, checks declaration bytes against the frozen commit,
retains all inputs and logs, and audits exact source and result identities.
The measured run used macOS, parent Python 3.9.6, cocotb 2.0.1 and Icarus 14
development. The consumer rejects paths containing spaces or Make metacharacters;
this is reproduction in the tested environment, not arbitrary-path portability.

Follow the stopping rule. Ordinary enumeration, assertions and serialization
supply the compared producer behavior under the stated shared dependencies.
Automatic refresh and portable replay alone therefore provide no demonstrated
distinct mechanism here. A different originality claim would need separate
evidence; neither baseline difficulty nor passing tests would establish it.

No developer-effort equality, new fault, universal tool superiority, physical
timing guarantee, silicon behavior or competition-selection prediction follows.
The input family retains its ideal synchronizer and event-order assumptions;
jitter, independent skew, variable synchronizer latency and analog effects
remain outside scope. No further hardware expansion follows from this result.
