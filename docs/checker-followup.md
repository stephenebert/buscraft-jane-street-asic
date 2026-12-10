# Checker and firmware validation follow-up

This is the 20 MHz engineering review. Its maintenance commands use the original two-engine checkout and its evidence archives. For the submitted 50 MHz design, use the [tagged replay instructions](current-release.md#check-the-tagged-checkout).

The code review found gaps in the supporting checks and one loader behavior
that needed clearer documentation. These changes leave the qualified Buscraft
RTL, physical settings and original evidence archives unchanged.

| Finding | Correction and evidence |
| --- | --- |
| A wrapped SDF expression could hide a bad arc from traversal. | The parser now refuses unsupported expression shapes and requires the retained entry inventory. The original checker accepted ten of twelve new malformed cases; the corrected checker rejects them. All six original exports still pass. [SDF review](archive/reviews/sdf-review.md). |
| The review integrity index omitted the latest hardware-limit evidence. | It now includes the original and corrected SDF/I/O packets, standalone reports, restoration receipts and historical checkout record, with cross-checks between them. It remains an integrity check, not a simulation. [Index](submission-index.md). |
| An intact I/O evidence packet could be reported as passed despite an unfavorable engineering outcome. | Integrity and engineering acceptance are separate. The standalone auditor returns exit 2 for unmet acceptance. Restoration also requires exact historical observations and rejects a mismatch with exit 1. The saved 12 main cases still pass; all three excessive-load controls still fail as expected. [I/O review](io-timing-envelope.md). |
| STOP leaves a staged loader byte available for a later command. | This existing contract is explicit in the datasheet and loading instructions. Ten fresh public-port RTL cases cover STOP, CLEAR, address changes and route staging across both engines. [Loader test](../experiments/loader_contract/README.md). |
| Some raw firmware generators bypassed structural validation, and an unused end label could name unloaded memory. | The assembler and raw generators share a final-image validator. All host-entry labels must name loaded words. The repeating UART image is checked after its last edit. All 2,509 compared images and labels match the preceding version. [Firmware receipt](../results/firmware_validation_followup.json). |

The firmware changes preserve explicit terminal-PAUSE exceptions only where
the host resets or changes PC before continuing, or where a test deliberately
checks an invalid fetch. Ordinary firmware must have a loaded continuation.
Structural validation does not prove termination, timing or protocol behavior.

The original reports remain historical records of their original checkers.
Small follow-up packets retain corrected sources and new rejection controls
while referencing the original raw observations. No prior failure is replaced
by a passing record.

## Verification

The [regression packet](../results/checker_followup_regressions.json) records
119 passing unit tests, eight passing high-address ISA cases and the expected
rejection of a deliberately broken branch encoder. The ten loader cases also
pass. Separate SDF and I/O packets retain their controls; the index has eleven
new rejection tests, passing normally and with Python optimization enabled.
That verification checked 76 artifacts and 376 retained source identities.

Those eight high-address ISA cases compiled the earlier fixed-bank `flex-v2`
top. Its core matches the current core byte for byte, but the historical receipt
has no hardware-profile field and is not a current routing-top execution. New
runs can select `experiments/flexibility/check_isa.py --hardware-profile flex-v3`;
the retained result remains unchanged.

For the focused firmware and index tests, use Python's standard library:

```sh
python3 -B -m unittest discover -s test -p test_uart_program.py
python3 -B -m unittest discover -s test -p test_protocol_program.py
python3 -B -m unittest discover -s test -p test_assembler_guards.py
python3 -B -m unittest discover -s test -p test_firmware_validation.py
python3 -B -m unittest discover -s test -p test_submission_index_hardware_limits.py
```

The [SDF](../experiments/sdf_inventory/README.md),
[I/O](../experiments/io_timing_envelope/README.md) and
[loader](../experiments/loader_contract/README.md) guides give their separate
entry commands. The first two re-audit retained observations; the loader
command executes RTL with an installed simulator. The local RTL checks here
used an already cached runtime, with no fresh dependency installation.

A [fresh local checkout](../results/checker_followup_checkout.json) of
`3599ec4dd0eab5732fa25da3f10d9974140fc179` passed the hardware binding, expanded
index, both corrected restorations and 38 focused unit tests. Its source tree
remained clean. The checkout used shared Git objects and existing Python/Git;
it did not install dependencies or rerun timing analysis. A receipt collector
initially misread SDF progress text as JSON. Its failure is retained; the SDF
command itself passed, and its saved receipt was checked before continuing.

## Keeping the evidence usable

A second review closed the five findings above and identified two maintenance
gaps. The index now also binds the firmware comparison, loader cases, regression
archive and historical clean-checkout record. It checks their reported outcomes
against retained files and source identities; it does not count the historical
checkout as execution of newer code. This document is required to exist, without
freezing its prose.

Five named documentation files may differ from their archived snapshots. The
index and restoration commands report those differences with both hashes;
archived bytes still pass the same integrity checks. All other source comparisons
remain strict. The two updated restoration wrappers and their shared policy are
bound separately in [the source policy](../results/evidence_source_policy.json).
No archive needs to be replaced to correct prose, and no archived report is
silently rewritten. The index also checks the complete retained SDF entry-count
dictionary, rather than a subset.

The standalone I/O auditor derives coverage from the supplied plan. The review
index separately requires the frozen five cases and three corners. This preserves
the distinction between auditing a new study and accepting this study's evidence.

Run these maintenance controls in the original engineering checkout with its retained evidence archives.

```sh
python3 -B -m unittest discover -s test -p test_submission_index_hardware_limits.py
python3 -B -m unittest discover -s test -p test_submission_index_checker_followup.py
python3 -B -m unittest discover -s test -p test_evidence_source_policy.py
python3 -B tools/check_submission_index.py
```

No measured application bottleneck justified a speedup. The supported target
remains 20 MHz. The SDF work is a structural inventory; gate tests remain
functional without SDF. No board or silicon measurements exist.
