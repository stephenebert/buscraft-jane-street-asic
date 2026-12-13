# October revalidation

For the later complete rerun, read the [October 27 report](revalidation-20261027.md).
The account below preserves the earlier campaign and its source identities.

The October 18–19 rerun found several host and reproduction problems. They are
fixed in `9fe0aa80db5a562dad1f4f83c2c468822c949865`, pushed to `main` on October 19.
The frozen RTL is unchanged. The October 27 supplement publishes the results
and clarifies which circuit each test exercised.

The [result summary](../../../results/revalidation_20261019_summary.json) and
[repair record](../../../results/revalidation_20261019_repairs.json) distinguish
execution from packaging. In particular, the older draft's source at
`9ee80c9` predates these repairs. Use `9fe0aa8` or a descendant for the current
race-window profile, not that draft's original source bundle.

## What ran

| Check | Result and scope |
| --- | --- |
| Fresh physical implementation | 28 metric checks and nine official layout prechecks passed at 20 MHz in 6x4 tiles. Five RTL and five freshly routed-netlist cases passed. Tools and PDK were pinned and reused. |
| Race-window sweep | 30 Linux/RTL cases on each engine; all 60 predictions matched. All 46 evidence rejection controls and 12 positive controls passed. |
| SPI recovery | 55 RTL/routed pairs reproduced, including concurrent UART. |
| Other application and controller work | Linux pulse/recovery, MAX31855 acquisition, controller, ownership, watchdog, decoder and portable-client checks have separate source identities and receipts. |
| Software regression | 1,614 tests in 116 modules passed from a clean full-history checkout. These are tooling tests, not 1,614 RTL simulations. Forty-five simulator or fixture modules are explicitly excluded from that command and checked separately. |

The inventory accounts for 46 documented experiment families. Some are exact
historical replays or saved-evidence checks. This is not a claim of 46 fresh
dependency builds or exhaustive verification of the circuit.

## October 27 follow-up

The [core replay](core-transition-replay.md) is now runnable from a checkout:
its exact retained testbench and three deliberately broken core copies are
tracked. A fresh replay passed all 524,288 constructed transitions and rejected
all three controls. This checks one-step behavior in eight constructed states,
not every reachable state or a complete protocol.

A separate [current-top supplement](../../../test/README.md#current-top-boundary-supplement)
passed five boundary tests on both engines: WAIT 4095, LIMIT 0, SKIPNE at word
127, an unwritten fetch, and rejection of a program write while paused.
The first WAIT test exposed an ambiguous stimulus edge. Its failed run is
retained; explicitly setting the output low before enabling it removed that
ambiguity, with the same 4,097-clock expectation and unchanged RTL.
The collector and result-gate regressions passed 75 tests. These follow-up
checks reused installed tools and are separate from the October 19 software
total and the historical five-case routed suite.

## Repairs

| ID | Problem | Change |
| --- | --- | --- |
| C1 | An interrupted portable transaction could leave a shared link usable. | Invalidate the link on interruption and rethrow; do not retry implicitly. |
| C2 | Optimized Python could remove assertions from an evidence auditor. | Refuse optimized execution before checking evidence. |
| R4 | The race wrapper rejected its documented profile and omitted its pin routes from the frozen declaration. | Accept the supported profile, freeze the routes and reject an incomplete declaration before simulation. The independent auditor is unchanged. |
| R1–R3 | Historical commands lacked their required revision or output setup. | Name the exact source and restore its inputs before replay. |
| B1 | Board source checks assumed two reviewed controller variants were identical. | Pin the permitted differences and reject unreviewed body or decorator changes. |
| D1 | HTTP 429 blocked fresh Linux source downloads. | Add an explicit, checksum-verified cached-source recovery path with its own provenance. |

The original download failure is retained. Recovery rebuilt kernel, module
and application binaries in a new workspace and passed 25 qualification
phases. It does not count as a successful fresh-network download.

## Source and evidence boundaries

The race execution was captured at `83d5d63`; that fix was cherry-picked into
`9fe0aa8`. The recorded comparison found no differences in execution sources.
The supplement includes the captured sources, so reviewers do not need that
side commit to resolve in the main branch. Raw receipts keep their original
identities.

The capture-time completion record says the fixes were not yet pushed. The
subsequent `push-receipt-20261019.json` records the push. This dated account
supersedes that publication status without rewriting either receipt. Private
correspondence from the local working report is not included.

The supplement contains selected raw software results, both race matrices,
their source snapshots, and the fresh physical receipt's declared files.
It also includes summary receipts for the broader campaign. It is not a
complete runtime or raw-data archive for every experiment. Historical release
assets and their original checksums remain unchanged.
The race export preserves sources, observations and completed audit reports,
but omits generated boot archives and root filesystems. Its full binary-
provenance auditor requires a fresh execution with the documented dependencies;
the reduced export alone cannot rerun that complete audit.

## Results that remain unfavorable

The reusable 1,500 microsecond notification requirement still fails. MAX31855
fault information survives acquisition, but the original display-value
prediction disagrees in seven profiles; the scale diagnostic explains that
observation. Overspeed and excessive-load controls still fail. A latency
candidate missed its declared benefit threshold, so the default is unchanged.

Functional routed tests have no SDF delays. There are no board or silicon
measurements.

## Read the October packet

The [October summary](../../../results/revalidation_20261019_summary.json) is in this checkout.
If you have the engineering packet `buscraft-review-2026-10-18-followup`, read
`START-HERE-20261027.md` and `REVALIDATION.md`, then verify
`REVALIDATION-SHA256SUMS`. The original `START-HERE.md` and `RELEASE.json` remain
historical assets covered by their original checksum list.

The October PDF and LaTeX/TikZ source (`docs/buscraft-writeup-source.zip`, not included)
were exported from Overleaf on October 27. Their
receipt (`results/overleaf_review_update_20261027.json`, not included) records hashes,
compilation, saved-source verification and visual checks. The source links use
reviewed revision `abd38e5`. Earlier release assets and PDF receipts remain
historical snapshots; the current reading copy is in the repository.

The [October 27 review follow-up](review-followup-20261027.md) adds host and
evidence-tool repairs, a 1,629-case software regression and stronger boundary
controls. Its receipts are separate from this campaign; it does not add another
full Linux or physical-flow execution.
