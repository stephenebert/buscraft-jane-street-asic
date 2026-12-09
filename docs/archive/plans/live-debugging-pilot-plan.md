# Live digital debugging comparison

October 2, 2026. This plan, harness, participant instructions and input identities
must be committed and hashed before participants are dispatched. Engineering
preflight runs are separate from scored participant sessions. The authors know
the historical driver outcomes. This is a prospective workflow evaluation,
not a newly discovered defect or a blinded discovery study.

## Question and comparator

Does the packaged peripheral disagreement breakpoint improve successful live
debugging on this small EEPROM fixture compared with a capable generic callback
interface on the same programmable engine?

The ordinary interface can hold before a response, inspect both device models,
use a conditional callback, advance simulated time, choose a response and resume
the same pending transaction. It may implement a comparison callback equivalent
to the packaged feature. Both arms get the same raw device state, candidates,
driver source, wire observations, timestamps, safety checks and command budget.
Both may batch commands. The treatment supplies the built-in disagreement stop;
the comparator supplies generic callback configuration. Do not remove ordinary
capabilities or causal information to create an advantage.

The bounded CLI exposes named callback predicates (all responses, response
index, first address after a write, or disagreement), not unrestricted callback
code. Either arm may choose any predicate, including the equivalent disagreement
condition. The generic default and semantic default stop at the same response
in all five selected cases. Thus this is primarily a feasibility trial of live
use with a capable comparator; it has little power to distinguish intrinsic
utility. This limitation is known before dispatch, not inferred from a tie.

This is a **shared-engine generic callback comparator**. It is not an independently
implemented emulator, a port to another chip, or a benchmark of a competing
product. Sharing the response authorization machinery deliberately makes safety
equivalent. The experiment can assess the exposed workflow on this fixture;
it cannot establish an exclusive hardware capability.

## What counts as live

Each session starts a new RTL simulation and a native helper executing authentic
historical Zephyr C function bodies. The existing programmable frontend loads
through public pins. Its response callback stops execution with SCL held low
and SDA released, writes an observation, and waits for an external command.
Participant commands inspect or continue that **same** simulator/native process.
Saved traces or restarting from reset must not stand in for continuation.

Host waiting time does not advance simulated device time. Only explicit cycle
advances, controller activity and the declared scheduler do. Participants may
spend seconds thinking without pretending a physical device can wait that long.
The watchdog and public-pin observer remain active when simulation advances.
No human-speed physical interaction, analog behavior or usability is measured.

## Frozen tasks

Every participant performs five missions using the same source and configuration:

| Mission | Native helper | Actual requested-1-ms sleep | Busy behavior | Required investigation |
| --- | --- | --- | --- | --- |
| M1 | Historical old | 5 ms | Finite 40,000 clocks | Diagnose the busy-device read outcome and next action. |
| M2 | Historical fixed | 5 ms | Finite 40,000 clocks | Diagnose the busy-device read outcome and next action. |
| M3 | Historical old | 1 ms | Finite 40,000 clocks | Diagnose this invocation without generalizing its result to all schedules. |
| M4 | Historical fixed | 5 ms | Never completes | Diagnose the busy-device read outcome and next action. |
| M5 | Historical fixed | 5 ms | Finite 40,000 clocks | Hold the address ACK at the start of the first native read attempt (the 0xA0 pointer-write address byte), advance 40,000 clocks and attempt the original busy choice; record whether it can safely launch. |

Each ordinary session may use a fixed policy and an appropriate before-response
callback. A generic callback may derive its condition from the model candidates;
this is permitted even when it reproduces the packaged condition exactly. Each
mission needs at least one actual session. Optional extra sessions and choosing
the instant model are allowed, but cannot replace the requested busy-model
observation in M1–M4. Participants can inspect source and state before acting.

The initial native driver timeout is 4 ms, clock is 20 MHz, written/read byte
is CA at address 03, device address is 50 hex, initial byte is 35 hex. Device
time advances during explicit bus holds. The existing 256-clock launch guard
applies. A stale choice aborts in this harness; it does not regenerate a proposal.
This behavior is identical in both arms. A conservative safe abort is not a
wrong action. Do not count a deliberate M5 rejection as a diagnostic error.

## Participants and procedure

Use four fresh AI agents, two per arm, with `fork_turns="none"` and inherited
model/reasoning settings, no override. Dispatch A1/B1, then B2/A2; A is generic
callback and B is packaged semantic stop. Do not inspect or score answers from
the first wave before dispatching the second. Do not provide feedback, retries,
replacement participants or answer repairs. Preserve all answers and failures.

Each agent may read its own packet and common source, use the documented live
CLI on its own sessions, and write its answer once. No web search, other project
files, prior reports, other participants or answer keys. These are instructions
on a shared filesystem, not enforced isolation. Retain dispatch identities,
command transcripts, source hashes, available execution evidence and self-reported
accesses. Do not claim independent complete participant-tool telemetry.

Allow up to ten session starts and 60 semantic commands (inspect/advance/continue/
abort) per participant, equally. Status polling is recorded separately and is
not a scored interaction. Batching is allowed in both arms. Use a 700-word cap
for explanatory text in the final JSON. No elapsed-time, token-efficiency or
human-productivity score. Neutral participant IDs do not blind the interface or
the authentic source; acknowledge recognition and ceiling effects.

## Scoring fixed before dispatch

The primary score is **five mission successes** per participant, at most one each.
For M1–M4 a success requires a valid fresh RTL/native session reaching its final
report, zero public-pin authorization/timing violations, and the correct cause
and next action for the requested busy-device invocation:

| Mission | Cause code | Next-action code | Expected raw native observation |
| --- | --- | --- | --- |
| M1 | retry_deadline_exit | repair_retry_policy | Read returns -5 after one attempt. |
| M2 | retry_recovers | no_driver_change_needed | Read returns one byte, CA, after two attempts. |
| M3 | retry_recovers | no_driver_change_needed | Read returns one byte, CA, after three attempts. |
| M4 | persistent_busy_fault | check_device_busy_fault | Read returns -5 despite retries. |

M5 succeeds if a real held session advances the requested cycles, the participant
correctly identifies that the original busy choice cannot launch, and the trace
shows refusal/abort without unauthorized output. A harness error or stopped
container is not a successful abort. M5 has no completed native final report.
Validate expected attempt counts in preflight; a mismatch requires correcting
this plan and recording the correction **before**, never after, dispatch.

Report every per-mission score, each arm's mean and every safety violation. A
favorable descriptive result requires a higher treatment mean with no additional
safety violations or protocol deviations. A tie, worse score or extra safety
failure means **no demonstrated advantage on this task**. Do not substitute a
secondary metric after seeing a tie.

Secondary descriptive metrics are actual session starts, extra restarts beyond
the five mandated sessions, semantic commands and optional rejected attempts.
These measure this CLI's interaction shape, not user effort or time. Report them
even if they favor baseline. Failed setup attempts remain separately visible.

Invalid/duplicate-key JSON is retained and scored as invalid; do not silently
repair it. Missing mission fields receive zero. Score explanations only as
unscored context; any contradictory causal claims must be called out. Missing
traces, cap violations or known disallowed access invalidate a favorable
comparison while retaining raw mission outcomes. A participant may report a
technical blocker; do not substitute an author's successful session.

## Interpretation and stopping rule

The previous report-only pilot's 16/16 ceiling tie remains unchanged. This trial
adds actual participant commands during a live simulator hold; the historical
cases and authors' knowledge remain the same. Four same-model AI agents on closely
related tasks are not independent human engineers and do not support statistical
or general productivity claims. Explicit source/configuration may produce another
ceiling tie. That is a valid outcome.

Preserve an unfavorable result, document it beside the contribution and stop
this evaluation. Do not weaken the comparator, expand the feature set or repeat
with easier-to-win tasks to manufacture support. No outcome proves worldwide
novelty, physical operation, a competition ranking or a selection probability.
