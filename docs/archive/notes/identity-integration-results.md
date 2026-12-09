# Integrated release checks

The identity/readback circuit and autonomous reply sequence are integrated into
`main`. The qualified three RTL files are unchanged from the candidate. The
previous 40 MHz release and frozen 20 MHz baseline remain available separately.

The [result record](../../../results/identity_integration_20261030.json) binds the tested
source, adapters and reports. The current draft release's `START-HERE.md` names
the later documentation/package commit and supplies every archive checksum.

| Check | Result and scope |
| --- | --- |
| Clean software execution | `acd6a95735a3b5a115737cf8c1afa8eb803df1cc`: 2,149 tests in 180 modules; zero failures, errors or skips. All 2,582 tracked files unchanged. |
| Separately run simulators | `87581683b9115b9cc5aacaa6a3138de4c9a568e5`: 12 RTL and the same 12 functional gate cases at 25 ns. Their tested RTL, tests and adapter implementation remain unchanged in the final checked source. |
| Later full routed reply matrix | Source `98374409c511082a9e077c2ec8c9e54bf7eab1be`: all 89 defined cases on the qualified final netlist, with 84 positive/isolation cases and five rejected faulty-firmware controls. All 113 complete public traces match retained RTL, including 24 restart captures; all 42 peer-UART pairs match. |
| Fresh Linux replay | Three cases from clean `acd6a957`: healthy/fault/recovery replies with zero reloads, identical constant-frame comparison with two reloads, and rejection of a non-advancing program. Both observer controls reject their intended defects. |
| Actual adapter execution | Nine cases each in CPython and a 128 KiB Unix MicroPython VM, plus four older-hardware controls. These use real RTL responses through an SDK-shaped facade. |
| Physical qualification | Exact candidate RTL, 28 metric checks and nine official prechecks; minimum setup/hold slack 1.467084/0.129622 ns. Full raw evidence restores without the original candidate checkout. |
| Current build preparation | Corrected preparation tool resolves the same accepted configuration and all 80 flow steps. This preflight executes no new CAD stage. |

The software command explicitly excludes 26 simulator and 22 fixture-CLI modules.
The separate executions above cover the listed cases, not every omitted module.
Python packages were installed without the pip cache; historical native-source
fixtures were restored from checked archives. The pinned simulator/runtime,
Linux kernel/module and CAD assets were reused. Fresh execution is distinct
from rebuilding those dependencies.

The later [routed result](../../../experiments/reply_sequence_routed/RESULTS.md) and
[receipt](../../../results/reply_sequence_routed_20261030.json) retain the original
88-pass/one-timeout invocation as failed. Its 3,600-second budget interrupted
the final control; only that control was completed manually in 646.19 seconds,
with the same compiled circuit, inputs and assertions. There were 90 attempts
for 89 completed cases. This adds gate observations compared with retained RTL,
with no fresh RTL run, physical flow or board measurement.

## Problems found during integration

The first clean checkout at `87581683` reported 2,077 passes, 39 failures and
30 setup errors. Historical test fixtures copied live RTL and then demanded an
older circuit's hash. One package also expected an older NOTICE. We changed the
fixtures to select existing, byte-identical retained files and made those
versions explicit in the evidence index. Production source guards and archived
observations remain unchanged. The corrected full run passed.

The independent review found a path bug in the new physical-preparation tool:
`build/../outside-new` passed its lexical containment test. The tool now rejects
parent traversal before reading evidence or invoking tools; two regression
tests cover the output guard. Archive verification also now binds the hash to
the same opened stream and detects pathname replacement during verification.
The final packet passes ten verifier tests and three restored-file tamper controls.

Both failed and successful runs remain in `integration-evidence.tar.gz`. The
[board review](current-board-review.md) and its
source receipt (`results/identity_board_review_20261030.json`, not included) explain the
wiring, voltage and clock questions that simulation cannot settle.

The [current write-up handoff](../../current-release.md) includes hardware identity,
verified uploads and autonomous three-frame replies in the illustrated document.
Its refresh receipt (`results/overleaf_identity_refresh_20261030.json`, not included) binds the
compiled PDF and editable source export. The
[technical report](verified-upload-and-replies.md) retains the detailed controls
and limits. This document refresh does not change the engineering executions or
tested source revisions recorded above.

Gate tests use no SDF delays. No assembled board, package or silicon has been measured.
