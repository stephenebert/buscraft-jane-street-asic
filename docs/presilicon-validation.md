# Validation without buying hardware

Scope set by Stephen on October 2, 2026: complete worthwhile digital ASIC
verification for Jane Street, with no parts purchase or physical prototype.
The FPGA/Pico kits and purchasing notes are retained optional work, not the
next required step. No supplier reply or board measurement is a prerequisite
for this validation milestone.

The [competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
asks for CMOS5L synthesis, placement/routing and timing checks; FPGA testing
is suggested if available. Selected designs are fabricated afterwards. Digital
evidence can support that decision, but cannot demonstrate a manufactured chip
or replace complete-shuttle integration and signoff.

## Additional checks selected before running

1. Replay the existing seventeen-case native Linux/MCP23017 demonstration on
   the exact October routed ASIC netlist. Keep the driver excerpts, firmware,
   public-pin harness, model, frozen cases, independent observer and acceptance
   conditions unchanged. Bind current implementation inputs and the netlist to
   the passed hosted flow; compile only the mapped circuit and pinned cell
   models. Preserve failures and compare the observed traces with the RTL run.
   This adds application coverage after mapping; functional cells without SDF
   still do not establish analog or physical pad timing.
2. Inspect the mapped request and protocol-input synchronizer chains and their
   routed timing. Reuse the recorded SDC, extracted interconnect and three
   characterized corners without adding exceptions. Check chain structure,
   first-stage use, actual placement and stage-to-stage paths. Positive timing
   margins are conditional evidence, not a metastability failure-rate result.
3. Check whether the available simulator actually implements the saved SDF
   delay and sequential timing constructs. Use small known-behavior probes
   before trusting a full run. Ignored annotations or unsupported timing checks
   must be reported as limitations, not a passing timing simulation.

Existing verification already covers the general protocol/loader suite,
stopped-clock reset and reload, fault controls, full layout generation,
manufacturing-rule checks, layout-versus-circuit agreement, official prechecks
and multi-corner static timing. Do not repeat the entire physical flow merely
to obtain another green report when its inputs have not changed.

## Existing implementation evidence

The October 6×4 CMOS5L design passed 28 selected physical checks, nine official
prechecks and fifteen functional gate-level test groups at its 20 MHz target.
The original hosted record, `hosted_ci_retry_20261001.json`, is outside this
checkout. The [release guide](current-release.md) lists the checks for the later
8×4 layout.
The [reset review](archive/notes/reset-qualification-review.md) additionally inspects reset
chain structure, release timing and public-pin reset behavior. Original reports
retain their original dates and exact input identities.

Static timing uses the recorded input/output delays, loads and nominal
interconnect extraction at fast, typical and slow cell corners. These are not
measurements, independent RC-min/RC-max corners or arbitrary-phase reset proof.
The controlled [startup contract](archive/notes/asic-reset-interface.md) remains part of
the handoff. Workload-specific power/current and actual pad/package behavior
are separate from functional simulation and default physical-flow estimates.

## Additional application result

The [mapped replay](../experiments/mcp23017_gate_replay/README.md) completed
all **17 scenarios and 469 unchanged application checks** on the exact hosted
final netlist. All seventeen complete traces are byte-identical to the original
RTL run. The independent receipt auditor passed 1,271 positive checks and
rejected sixteen deliberate corruptions; four input guards reject an incorrect
netlist hash, behavioral RTL substitution, missing PDK model and existing output.

The first replay attempt stopped at a strict source-identity check. The original
checker had subsequently gained a simulator-launcher option. The successful
runner pins both complete checker hashes and confirms identical syntax trees
for the reused workload, assessment and firmware-description functions. All
other original application inputs still match; no application expectation was
relaxed. Both attempts are retained.

Only the three pinned cell-model files, mapped circuit and public-pin testbench
were compiled. The unchanged original RTL was retained for identity checking,
not used as the simulated implementation. The result closes application
coverage after mapping, without becoming a general equivalence proof or adding
physical delay to the ideal digital timeline.

## Mapped synchronizer result

The [input-synchronizer review](../experiments/presilicon_cdc_review/README.md)
passed for all five request/protocol-input chains. It checked distinct stages,
first-stage consumers, reset/enable gating, actual placement and clock paths.
All thirty explicit minimum/maximum paths across three cell-library corners
have positive slack: the smallest setup margin is 47.789970 ns and the smallest
hold margin is 0.147184 ns. These are interstage margins, not the whole chip's
worst margins. The unchanged hosted constraints and nominal extracted RC were
used. Nine checker tests, including deliberate corruptions, pass.

The two input chains on different clock leaves were analyzed with their actual
clock paths. Ten unannotated drivers were accepted only after verifying that
they have no mapped consumers. This is a bounded structural and static-timing
review, not an analog metastability/MTBF calculation or arbitrary-phase input
proof. Earlier checker-preparation failures remain saved alongside the final
successful run; no production RTL, placement or constraints were changed.

## Simulator capability result

The [short SDF probe](../experiments/sdf_feasibility/README.md) confirms that
the local Icarus simulator applies the selected 3 ns buffer and 2 ns flip-flop
delays, yet reports `TIMINGCHECK not supported`. It does not detect an injected
1 ns setup interval against a 10 ns requirement. Its result explicitly records
`full_sdf_validated=false`. A historical bounded whole-netlist annotation probe
timed out; it is not a completed timing simulation or evidence of a chip fault.

We therefore retain extracted static timing and functional mapped simulation
as separate evidence. A simulator run that ignores sequential timing checks
cannot replace the timing reports. Complete SDF verification would require a
compatible simulator and an annotation-coverage review; no commercial tool or
hardware purchase is required by the competition brief merely to submit.

The [supplement inventory](../results/presilicon_supplement_package.json)
records the hash of `presilicon_validation_20261002.json`, the separate
validation record for these results, source identities and limitations. Detailed local
logs are under the named `build/` directories; the experiment READMEs give
reproduction commands and prerequisite cached artifacts. This supplement is
not retroactively included in the older reviewer download packages. The
[separate checked supplement](archive/notes/presilicon-evidence-package.md) now collects the
current reports, selected evidence, matching layout and committed source copy.

## Remaining external and release steps

The eventual shuttle's accepted design, pad/clock/reset/enable contract and
SDK must be reconciled with the submission before fabrication. Actual
manufactured-chip measurements follow fabrication, as described in the
[silicon validation plan](archive/notes/silicon-validation-plan.md); those fields stay
pending. They are not a request for Stephen to buy prototype parts.

Public release and the final entry form remain separate submission steps.
The repository stays private until Stephen authorizes publication. Passing
verification supports engineering credibility, not universal originality or
a prediction that Jane Street will select the design.
