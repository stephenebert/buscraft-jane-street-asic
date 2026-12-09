# Live digital comparison: no advantage demonstrated

> Historical record. Some paths below refer to files in the original engineering workspace. For the selected design, see the [reviewer guide](../../reviewer-start.md).

October 2, 2026. All four fresh AI participants completed **5/5 missions**.
Each used five simulator sessions and six semantic commands, with no extra
restarts, setup failures or observed public-pin safety violations. The packaged
disagreement stop did not improve mission success or reduce interactions against
the capable generic callback interface on these tasks.

| Interface | Participant | Mission successes | Fresh sessions | Commands | Extra restarts |
| --- | --- | --- | --- | --- | --- |
| Generic callback | A1 | 5/5 | 5 | 6 | 0 |
| Generic callback | A2 | 5/5 | 5 | 6 | 0 |
| Packaged disagreement stop | B1 | 5/5 | 5 | 6 | 0 |
| Packaged disagreement stop | B2 | 5/5 | 5 | 6 | 0 |

Each participant's single rejected command was the deliberately expired-response
challenge. It is successful safety behavior, not an unnecessary restart or
diagnostic mistake. The frozen favorable-result criterion was not met.

## Actual interaction and comparator

Twenty fresh local Docker sessions executed the unchanged public-pin RTL and
authentic historical Zephyr C helper bodies with native platform shims. External
commands continued a held reply in the same simulator/native session. No saved
trace replaced execution. The previous report-only pilot's
[16/16 ceiling tie](../reviews/diagnostic-pilot-review.md) remains unchanged.

The four diagnostic missions reproduced the old helper's missed retry after a
five-millisecond sleep, corrected-helper recovery, old-helper recovery with
one-millisecond sleeps, and a permanently busy device. In the fifth mission,
each participant held proposal 7 at cycle 8,721, advanced 40,000 clocks, and
attempted the original busy choice at cycle 48,721. Programming had completed
at cycle 46,693, so the proposal was rejected without a grant or disputed reply
launch. No native final result was fabricated for the aborted invocation.

Both interfaces received identical source, raw state, timestamps, response
choices and freshness checks. The generic interface allowed named callbacks,
including the same disagreement predicate as the packaged feature. Both defaults
stop at the same response in all five cases. That equivalence and the trial's
limited power to establish an advantage were disclosed before dispatch.

This is a shared-engine comparator, not an independently implemented emulator
or competing-product benchmark. Host thinking time pauses simulation; only
explicit cycle advances and simulated bus/scheduler operations advance device
time. Human-speed physical interaction and developer productivity remain unmeasured.

## Frozen procedure and evidence

The [plan](../plans/live-debugging-pilot-plan.md), harness, packet/scoring tool and common
instructions were committed at `63c71e3` before dispatch. The
[declaration](../../../results/live_debugging_pilot_declaration.json) binds exact inputs
and packets. Two fresh-context agents per arm ran A1/B1, then B2/A2, with inherited
settings and no model override, feedback, replacement or answer revision. No
answer files or scored session outcomes were inspected until all four finished.
A1's unsolicited completion notice included aggregate session/command counts;
the second wave remained unchanged.

Ten engineering preflight sessions passed, with equal public observations in
all five pairs. Nine validator tests and a separate 22-check audit exercised real
receipts, wrong proposal IDs, ordinary aborts, altered timing, unauthorized launch,
changed trace hashes, duplicate answers and incomplete participant declarations.
Author-generated scorer fixtures and earlier audit setup attempts remain separate
from participant outcomes.

The completed record (`results/live_debugging_pilot.json`) retains raw answers,
scores and artifact identities. A final separate audit verified all 20 runs,
18 declared source files against committed Git blobs, 20 distinct offline CPU-only
containers, same-session continuation, stale refusals and equal wire/model/native
observations across participants for every mission. It found no causal prose
contradictions and confirmed all 668 study files were unchanged.

Participants reported no disallowed access or technical blocker. They recognized
the general retry/deadline pattern but did not report recognizing these exact
revisions. Self-reports cannot exclude pretraining familiarity. Access restrictions
were instructions on a shared filesystem, not enforced isolation; complete
independent participant-tool telemetry is unavailable. Four same-model agents on
closely related, explicitly configured tasks do not support statistical or
human-performance claims.

## Reproduction and decision

The [live CLI](../../../tools/live_eeprom_session.py) provides `start`, `command`,
`status` and `finish`; the last records completion and removes the stopped
container. The [pilot tool](../../../tools/live_debugging_pilot.py) prepares packets
and scores recorded sessions. No GPU, SSH, physical board, new GitHub job,
publication or RTL change was involved.

The recorded pilot expects its exact cached ARM64 runtime and original host paths;
a fresh checkout/runtime requires a fresh declaration. Do not rewrite historical
receipts to make relocated artifacts pass. Fresh agents may answer differently.
The ordinary `./demo/reviewer/run.sh` remains the portable core demonstration.

Retain the working live interaction and this unfavorable comparison. It does not
strengthen a claim of faster, more accurate or less repetitive debugging. Keep
the contribution framed as a demonstrated time-aware peripheral application with
credited precedents. Do not weaken the baseline or repeat these cases to
manufacture an advantage. This evidence supplies no selection probability.
