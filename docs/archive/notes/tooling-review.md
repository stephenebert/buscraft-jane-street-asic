# Tooling review and fixes

Reviewed October 12, 2026. The Buscraft RTL, physical constraints and engineering
release at `39baefd` are unchanged. This pass repairs host tooling and tightens
evidence acceptance; it adds no hardware capability.

| Finding | Change |
| --- | --- |
| The eight-fault mutation result could be mistaken for Buscraft coverage. | Label it as legacy-v1 throughout its guides. The current design's separate controls remain in the [formal review](formal-safety-review.md). |
| Assembly could branch or fall through into unloaded words. | Validate raw encodings, loaded branch destinations and both conditional paths, including ordinary RESUME. Loops and explicit TRAP remain legal. See [program checks](https://github.com/stephenebert/buscraft-submission/blob/fea9548b4396ade6b4472488745a15764032b41d/docs/build-and-bringup.md#write-a-program). |
| CI searched XML for the word `failure`. | Require the exact five Buscraft or fifteen legacy tests, their module identities, and no failures, errors, skips or retries. |
| An older Linux fixture compared signed errors with an unsigned count. | Accept negative errno replies; check the bound only for nonnegative counts. A compiled test of the actual reply handler catches the previous defect. |
| SPI restoration could accept a stored negative verdict without requiring a failure. | Require both named controls to fail the deselection-release bound when their raw traces are re-audited. |
| JTAG expected data came from the result under review. | Bind engines, IDCODE/BYPASS patterns and negative-control expectations to the independently frozen plan. |

The focused suite passes **336 tests**, repeated from a clean checkout of
`a674f53` using installed dependencies. Twenty-four representative firmware
images remain byte-identical to their previous versions, including the
34-word recovering SPI target, 34-word JTAG controller, 50-word recovery
target and 64-word repaired trigger. The [result record](../../../results/tooling_review.json)
binds tested sources and receipts.

A subsequent optimization check passes **17 focused tests**, including 29
subprocess scenarios. SPI restoration now enforces its requirements under
ordinary Python, `-O`, `-OO` and `PYTHONOPTIMIZE=1/2`. The older MCP bring-up
runner refuses optimization before creating output or launching tools, since
its test assertions must remain active. Authentic SPI restoration produces
identical ordinary/optimized results: 47 raw audits, eight UART comparisons
and two rejected controls. The [follow-up record](../../../results/tooling_optimization_review.json)
retains these separate sources and receipts; the original 336-test record
remains unchanged.

Fresh restoration checks 462 SPI files and 149 JTAG files, repeating 47 SPI
audits, eight UART comparisons and 18 JTAG audits. Routed restoration checks
1,366 files, repeats 47 audits and eight UART comparisons per implementation,
and confirms all 55 RTL/routed trace pairs remain byte-identical. Tests also
substitute self-consistent incorrect patterns and passing observations into
negative controls: the tightened checkers reject them.

## Preserve the meaning of old evidence

Captured source, observations, netlist and cell-model hashes remain strict.
The SPI restorers also require the current production RTL to match the frozen
design. Differences in current helpers are listed explicitly; restoration
does not qualify those changed helpers. Original archives and receipts remain
unchanged.

The recipe experiment deliberately freezes its compiler and auditor together.
Use the [qualified checkout](../../../experiments/recipe_preflight/README.md#run-it)
for that workflow, with absolute paths to new recipes or external HEX. The
current launchers refuse mismatched sources before downloading or simulating.
The newer assembler's guards do not change that experiment's source pins.

The Linux fixture repair has a compiled CPU regression, not a new complete
Linux/RTL run. Historical binaries remain historical; a run using the repaired
fixture must rebuild its kernel module.

## Decisions retained

The host link attaches after controlled reset with REQ and ACK at zero. A
timeout invalidates it; recovery requires the documented reset and a new
link. Sampling ACK alone cannot reveal whether a partially sent command
committed. Automatic global reset would also disturb the peer engine.

The review package uses the illustrated write-up and interactive evidence report;
the video is removed. A two-engine SPI loopback could later help board bring-up,
but is not needed to explain the demonstrated Linux recovery application.

No new RTL simulation, kernel boot, physical build or silicon measurement was
performed in this pass. Earlier gate simulations remain functional without
SDF. Repository access stays private and Actions stays disabled.
