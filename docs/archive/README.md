# Earlier designs and retained tests

The [submission](../current-hardware.md) is one 50 MHz four-engine chip. Use the [origin table](../results.md) to see which experiments ran again. The [experiment index](experiments.md) links the older questions to the current tests. The [notes](notes/) collect earlier design ideas and bench proposals.

| Historical records | Starting points |
|---|---|
| [Peripheral experiments](peripherals/) | [EEPROM trial](peripherals/eeprom-breakpoint-plan.md) · [Wiring guide](peripherals/eeprom-wiring-guide.md) · [TMP117 sensor](peripherals/tmp117-sensor-review.md) · [Read and clear](peripherals/tmp117-read-clear-contract.md) |
| [Trial plans](plans/) | [Serial timing](plans/serial-origin-experiment-plan.md) · [Stalled host](plans/stalled-host-plan.md) · [Workflow comparison](plans/workflow-comparison-plan.md) |
| [Engineering reviews](reviews/) | [Implementation audit](reviews/implementation-bug-review.md) · [Follow-up](reviews/implementation-review-followup.md) · [Routing](reviews/pin-routing-physical-review.md) |

The [one-shot HX711 study](evidence/evidence-hx711-one-shot.json) and [separate fault-injector prototype](evidence/evidence-fault-injector.json) document earlier 8×4 experiments. The [50 MHz results](../results.md) identify which workloads ran again.

For the original paths and script hashes in the EEPROM, TMP117 and trial reports, use the [snapshot before those records moved](https://github.com/stephenebert/buscraft-submission/tree/ff7c4af1a14e4a114d7007fb48542398194c5097). The [TMP117 test](../../experiments/tmp117_sensor_gate.py) reads and hashes the [model contract](../tmp117-experiment-contract.md) and the [workload selection](../stateful-sensor-next-step.md), so both stay at their original paths. The [EEPROM review](../eeprom-breakpoint-review.md) also retains its original path for older reports. The pinned device model cites the former path of its [behavior contract](peripherals/programmed-device-contract.md). Some reviews name files from earlier workspaces and release bundles.

The [diagnostic plan](plans/diagnostic-pilot-plan.md), [pilot results](reviews/diagnostic-pilot-review.md), [original instruction set](notes/programmable-io.md) and [engineering walkthrough](notes/reviewer-walkthrough.md) describe earlier work. For their original paths, use the [snapshot before this cleanup](https://github.com/stephenebert/buscraft-submission/tree/11eabaa7301292f9847f21259bd9a78c927c0390/docs).

For other files in `notes/`, use the [earlier snapshot](https://github.com/stephenebert/buscraft-submission/tree/445214798c056960ccbfe705b85d175cdac296ea). The [workflow archive](workflows/) retains the old job definitions verbatim, including the early jobs that required the engineering repository. The [active jobs](../../.github/workflows/) cover Buscraft tests and the Tiny Tapeout layout.

| Era | What to read | What changed |
|---|---|---|
| Single engine | [Legacy contract](notes/programmable-io.md) · [recorded MCP23017 walkthrough](../../demo/judge_walkthrough/README.md) | 64 instruction words, 20 MHz. The original interpreter and `test/rtl_mutations.json` belong here. |
| Two engines | [6×4 review](reviews/competition-readiness.md) · [interface](../flex-migration.md) · [8×4 tag](https://github.com/stephenebert/buscraft-submission/tree/buscraft-review-8x4-2026-11-22-standard) | The 128-word family includes the old `test/current_core_mutations.json` catalogue. The November 8×4 ran at 40 MHz. |
| Two engines, 512 words each | [Two-engine SRAM layout](https://github.com/stephenebert/buscraft-submission/tree/buscraft-review-build5-sram512) | 512 instruction words per engine. |
| Four engines, 40 MHz | [Four-engine fallback](https://github.com/stephenebert/buscraft-submission/tree/buscraft-review-build6-quad) | Shared data memory and four engines at 40 MHz. |
| Final design, 50 MHz | [Selected instruction set](../isa.md) · [test map](../../test/README.md) | Full-cycle fetch and private 16-bit arithmetic. The top name retains the suffix `flex6`. |

The historical commit and tag links above refer to the earlier private submission repository. Its release drafts and older tags belong to that repository. The standalone review tag selects the 50 MHz design. Use the [submission downloads](../current-release.md) to check the submitted chip.

Earlier build directories under `hardware/` and board fixture plans describe prior designs or proposed measurements. None is an additional chip for submission. Use [the source list](../../src/README.md) for the routed design.

The historical routing tests use `39baefd6` and the recipe examples use `21fdc313`. Both commits and the [October hosted job](../hosted-single-job.md) belong to the private engineering repository `stephenebert/buscraft`. The [50 MHz tests](../../test/README.md) run from this checkout.
