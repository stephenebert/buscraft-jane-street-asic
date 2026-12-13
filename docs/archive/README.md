# Earlier designs and retained tests

The [submission](../current-hardware.md) is one 50 MHz four-engine chip. Use the [origin table](../results.md) to see which experiments ran again. The [experiment index](experiments.md) links the older questions to the current tests. The [notes](notes/) collect earlier design ideas and bench proposals.

| Historical records | Starting points |
|---|---|
| [Peripheral experiments](peripherals/) | [EEPROM trial](peripherals/eeprom-breakpoint-plan.md), [Wiring guide](peripherals/eeprom-wiring-guide.md), [TMP117 sensor](peripherals/tmp117-sensor-review.md), [Read and clear](peripherals/tmp117-read-clear-contract.md) |
| [Trial plans](plans/) | [Serial timing](plans/serial-origin-experiment-plan.md), [Stalled host](plans/stalled-host-plan.md), [Workflow comparison](plans/workflow-comparison-plan.md) |
| [Engineering reviews](reviews/) | [Implementation audit](reviews/implementation-bug-review.md), [Follow-up](reviews/implementation-review-followup.md), [Routing](reviews/pin-routing-physical-review.md) |

The [one-shot HX711 study](evidence/evidence-hx711-one-shot.json) and [separate fault-injector prototype](evidence/evidence-fault-injector.json) document earlier 8×4 experiments. The [50 MHz results](../results.md) identify which workloads ran again.

The original EEPROM, TMP117 and trial reports used the paths and script hashes at `ff7c4af1` in the earlier submission repository. The [TMP117 test](../../experiments/tmp117_sensor_gate.py) reads and hashes the [model contract](../tmp117-experiment-contract.md) and the [workload selection](../stateful-sensor-next-step.md), so both stay at their original paths. The [EEPROM review](../eeprom-breakpoint-review.md) also retains its original path for older reports. The pinned device model cites the former path of its [behavior contract](peripherals/programmed-device-contract.md). Some reviews name files from earlier workspaces and release bundles.

The [diagnostic plan](plans/diagnostic-pilot-plan.md), [pilot results](reviews/diagnostic-pilot-review.md), [original instruction set](notes/programmable-io.md) and [engineering walkthrough](notes/reviewer-walkthrough.md) describe earlier work. Their original paths are recorded at `11eabaa7` in that repository.

The other files in `notes/` came from `44521479`. The [workflow archive](workflows/) retains the old job definitions verbatim, including the early jobs that required the engineering repository. The [active jobs](../../.github/workflows/) cover Buscraft tests and the Tiny Tapeout layout.

| Era | What to read | What changed |
|---|---|---|
| Single engine | [Legacy contract](notes/programmable-io.md), [recorded MCP23017 walkthrough](../../demo/judge_walkthrough/README.md) | 64 instruction words, 20 MHz. The original interpreter and `test/rtl_mutations.json` belong here. |
| Two engines | [6×4 review](reviews/competition-readiness.md), [interface](../flex-migration.md), [November 8×4 layout](../../results/tt_standard_8x4_45102735164.json) | The 128-word family includes the old `test/current_core_mutations.json` catalogue. The November 8×4 ran at 40 MHz. |
| Two engines, 512 words each | [Build 5 workloads](notes/build5-compatibility.md) | 512 instruction words per engine. |
| Four engines, 40 MHz | [Build 6 experiments](../../experiments/build6/README.md) | Shared data memory and four engines at 40 MHz. |
| Final design, 50 MHz | [Selected instruction set](../isa.md), [test map](../../test/README.md) | Full-cycle fetch and private 16-bit arithmetic. The top name retains the suffix `flex6`. |

The earlier tags `buscraft-review-8x4-2026-11-22-standard`, `buscraft-review-build5-sram512` and `buscraft-review-build6-quad` belong to `stephenebert/buscraft-submission`. Use the [review tag and downloads](../current-release.md) in this repository to check the submitted 50 MHz design.

Earlier build directories under `hardware/` and board fixture plans describe prior designs or proposed measurements. None is an additional chip for submission. Use [the source list](../../src/README.md) for the routed design.

The historical routing tests use `39baefd6` and the recipe examples use `21fdc313`. Both commits and the [October hosted job](../hosted-single-job.md) belong to the private engineering repository `stephenebert/buscraft`. The [50 MHz tests](../../test/README.md) run from this checkout.
