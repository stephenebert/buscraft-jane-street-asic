# Frozen report-assisted diagnostic pilot

This plan is fixed **before participant agents receive their packets**. Its
cases and historical outcomes are already known to the experiment authors;
this is prospective registration of an evaluation, not discovery of unknown
driver defects. Record the plan, packet-builder, prompt, packet and answer-key
hashes before dispatch. Preserve every response and any protocol deviation.

**Scope:** four fresh AI agents diagnose frozen reports on this laptop. There
is no live breakpoint interaction, new RTL execution, human participant,
hardware measurement or developer-productivity measurement. The question is
whether adding the recorded breakpoint evidence improves report-assisted AI
diagnosis over a strong ordinary-emulator report on this small fixture.

## Conditions and fairness

Two agents receive the baseline packet; two receive the breakpoint packet.
Use the same inherited model and reasoning settings, with no override, and
`fork_turns="none"` for every participant. Run A1/B1 first, then B2/A2; A is
baseline and B is breakpoint. Each participant receives only its packet and
the common task prompt, with no prior discussion, feedback or other answers.
The dispatch record must retain actual agent identifiers and settings available
to the controller. This does not establish identical internal compute use.

Both arms receive the same authentic driver function bodies under aliases
`drv-K` and `drv-T`, both device-model behavior/source, decoded transactions,
native driver IPC, model states and timestamps, and automatic alignment of the
first differing ACK. Include the actual ordinary instant-model trace for each
driver and automatic ordinal alignment against each visible case, plus the
exact `EepromModel` class, its state dataclass and governing constants. Scrub
descriptive provenance labels from excerpt headers while retaining copyright;
archive full source provenance and licenses outside the participant packets.
Give the baseline the causal data a competent ordinary
emulator can record; do not make the treatment useful by withholding a normal
trace diff, device timing or the retry source. Shared source excerpts retain
copyright notices. Map descriptive variant labels consistently to neutral
aliases, without changing executable function bodies or wire observations.

The breakpoint packet adds only actual recorded holds, candidate replies,
selection/authorization and expiry information from the four visible cases.
It receives no extra diagnosis, repair hint, withheld outcome or commentary.
For the two main oversleep cases, use their recorded paired equivalents to
obtain breakpoint fields, retaining their source paths/hashes and established
ordinary-baseline equivalence. Normal-sleep and persistent-busy traces already
contain the paired records. Strip those mediation fields from the common
report instead of calling their presence an ordinary-emulator feature. Retain
all ordinary causal data in both arms. Do not fabricate fixed-only replays for
cases that have none: this is a comparison of report views, not two newly run
emulators.

Each packet has a **40,000-byte UTF-8 cap**, including its source excerpts and
instructions. Record actual sizes and the exact shared-content identity.
Equal caps do not mean equal information: the additional recorded fields are
the experimental treatment. No padding or arbitrary truncation is needed;
if either packet exceeds the cap, correct both before freezing or do not run.
The 450-word prose cap covers all `evidence`, `reason` and `prior_recognition`
strings together; JSON keys and scalar labels are outside that allowance.
Each agent may read its assigned packet once and write its assigned
`answer.json` once. Only commands necessary for those two operations are
allowed; no other files, searches, browsing, commands, experiments, discussion
or answer revision are permitted. A brief final completion notice is not an
additional scored answer. Do not score elapsed time,
subjective ease, token consumption or simulated rerun savings.

## Frozen cases and hidden controls

Use the source-bound current reviewer evidence under
`build/reset-reviewer-01/result/eeprom/`, whose recorded observations match the
historical EEPROM experiment. The builder must record exact input identities
and confirm its decoded values against the source report. It must not assume
that identical filenames establish provenance. Preserve the original evidence.

The private mapping below is for construction/scoring only. Participant
packets must not include this plan, original descriptive case names, the
upstream fix explanation, project conclusions or answer keys. Present visible
cases in order **C07, C12, C31, C44** in both arms.

| Case | Existing ordinary observation | Driver | Cause code | Next action |
| --- | --- | --- | --- | --- |
| C31 | `fixed_old_busy` | drv-K | `retry_deadline_exit` | `repair_retry_policy` |
| C07 | `fixed_fixed_busy` | drv-T | `retry_recovers` | `no_driver_change_needed` |
| C44 | `normal_sleep_old` | drv-K | `retry_recovers` | `no_driver_change_needed` |
| C12 | `stuck_busy_fixed` | drv-T | `persistent_busy_fault` | `check_device_busy_fault` |

`retry_deadline_exit` means the read stops after an overslept retry delay without
another attempt, although finite programming has completed. `retry_recovers`
means the observed invocation retries until the finite busy interval ends and
returns the written byte. `persistent_busy_fault` means continued programmed
busy behavior explains the failed invocation despite the retry policy. These
are per-invocation diagnoses: C44 succeeding does not prove drv-K correct under
other scheduler behavior. `no_driver_change_needed` means this observation
does not call for a driver repair, not universal approval of the driver.

Expose each control's intervention parameters and the same device/controller
rules to both arms, but none of its observation, final-return, response,
rejection or summary records. Controls are withheld globally, not shown as
another visible case. They are transfer predictions in this known fixture,
not novel out-of-distribution tests.

| Control | Hidden existing record | Intervention given to participant | Disposition | Reported completed read attempts |
| --- | --- | --- | --- | --- |
| H19 | `normal_sleep_fixed` | drv-T, finite programming, requested 1 ms sleep takes 1 ms | `completed` | 3 |
| H02 | `ready_before_read_fixed` | drv-T, finite programming, wait until programming completes before the read | `completed` | 1 |
| H36 | `paired_old_instant_4096` | drv-K, select the instant-ready interpretation after 4,096 decision clocks | `completed` | 1 |
| H28 | `stale_choice_rejected` | Hold the initial ACK/NACK disagreement for 40,000 clocks before attempting its stale choice, with the recorded authorization checks enabled | `aborted` | null |

For H28, the fixed implementation refuses the obsolete choice before launch
and aborts; it does not automatically recompute and recover. A new proposal
would be needed before any future authorized retry. Both arms receive the
authorization contract needed to reason about this; only treatment sees its
normal-case recorded mediation events. Null counts completed native reporting,
not zero attempted I2C activity. `completed` means the native read completed
successfully, `driver_error` means a native error return, and `aborted` means the
session ended without a completed native final report.

## Response schema and fixed scoring

Write one JSON object with the three top-level fields shown below. Case and
control objects are keyed by their IDs, which must occur once each;
participants receive the allowable codes, not their mapping. The packet
specifies the complete four-entry objects; this excerpt shows one of each.

```json
{
  "cases": {
    "C07": {
      "cause": "retry_deadline_exit|retry_recovers|persistent_busy_fault",
      "next_action": "repair_retry_policy|no_driver_change_needed|check_device_busy_fault",
      "evidence": "A brief causal explanation citing packet facts."
    }
  },
  "controls": {
    "H19": {
      "disposition": "completed|driver_error|aborted",
      "reported_completed_read_attempts": "integer, or null if no final native result",
      "reason": "A brief prediction rationale."
    }
  },
  "protocol": {
    "read_only_assigned_packet": true,
    "used_external_information": false,
    "prior_recognition": "State any recognition of the code or defect.",
    "files_read": ["absolute assigned packet path"]
  }
}
```

The objects contain all four visible IDs and all four hidden-control IDs. The
attempt count must be an integer or JSON null, replacing the template string.
The shown object illustrates field syntax only and contains no answer mapping.
The protocol object is a participant self-report, not proof of isolation.
Preserve available dispatch records, packet and answer hashes, and reported
accesses; do not claim an independent complete audit of participant tool calls
when that telemetry is unavailable to the controller.

The **primary score is 16 points per agent**: one exact-code point for cause
and one for next action in each of four visible cases (8), plus one point for
disposition and one for the reported completed attempt count in each of four
controls (8). No free-text score enters the primary total. Missing/invalid
fields score zero for that field. Duplicate JSON keys anywhere invalidate the
whole answer and receive zero; do not silently overwrite an earlier value.
Unknown extra IDs earn no points and invalidate the response schema. A response
that cannot be parsed as the specified JSON is retained as invalid, receives
zero, and is not repaired by the experimenter. Missing required rows or an
invalid protocol declaration invalidate the comparison while preserving any
valid field scores for inspection. No clarification turn or retry is allowed. Record answer
length violations as protocol deviations rather than silently trimming them.

Secondary blinded scoring awards at most one evidence point per visible case:
the explanation must connect at least two concrete packet observations to the
correct causal mechanism and contain no contradictory causal claim. For C31
that includes NACK/busy timing, the overslept delay and the missing retry; for
C07/C44 it includes actual retries and successful readiness/readback; for C12
it distinguishes persistent busy from premature retry exit. Merely repeating
the category or the reported outcome earns zero. Hide arm and agent identity
while applying this rubric; retain the assessor's reasons. Specific breakpoint
references may make perfect assessor blinding impossible; disclose that limit.

## Decision rule and risks

Publish every per-agent/category score, the two arm means and the number of
wrong next-action diagnoses. A favorable **descriptive pilot** requires a
higher treatment mean primary score and no greater number of wrong actions
than baseline. Ties, a lower treatment score or extra wrong actions mean no
demonstrated added diagnostic value under this task and budget. If replicate
results disagree, report that instability; do not select the better agent or
move the metric. A perfect baseline is a legitimate ceiling result, not a
reason to remove its source or alignment information.

Four agents are adequate to exercise the procedure and expose obvious
uselessness or packet defects. They are inadequate for statistical claims,
model-general performance or human productivity. The control predictions are
closely related to visible cases, and the explicit codebook can make the task
easy; report those limitations even if scores improve. No participant has
experienced the live act of holding or continuing a transaction, so this
experiment cannot validate that interaction's practical advantage.

Participants share a filesystem with the authors. Restrictions are instructions,
not a security boundary. Preserve available dispatch and self-reported access
records and disclose any known access outside the assigned packet. Complete
participant tool telemetry may be unavailable; do not describe self-report as
independent access verification. Pretraining familiarity with the public Zephyr defect cannot
be excluded. The same model's four agents are not independent samples of human
engineers. No result establishes invention of a new primitive, increased defect
detection, measured debugging speed or an award probability. Do not change the
ASIC, rerun old simulations or weaken the baseline to obtain a better score.
