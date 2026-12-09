# Diagnostic pilot: no added accuracy demonstrated

> This is an earlier design record. For the 50 MHz four-engine submission, see the [reviewer guide](../../reviewer-start.md).

The first frozen pilot returned a **ceiling tie**. All four AI participants
correctly classified the four recorded cases and predicted all four withheld
controls: **16/16 per participant**. Adding the recorded breakpoint fields did
not improve diagnostic accuracy over the strong ordinary-emulator report.
The predeclared favorable-result criterion was not met.

| Report condition | First participant | Second participant | Mean | Wrong next actions |
| --- | --- | --- | --- | --- |
| Ordinary-emulator evidence | 16/16 | 16/16 | 16/16 | 0 |
| Same evidence plus breakpoint records | 16/16 | 16/16 | 16/16 | 0 |

A separate fresh assessor, given explanations under neutral participant labels,
awarded all four participants 4/4 on the secondary causal-evidence rubric.
Those points are not added to the primary total. Participant/arm labels were
removed; wording could still reveal aspects of the condition, so assessor
blinding was limited. The reasons and assessment are preserved verbatim.

This is a completed experiment with an unfavorable result for the proposed
added-accuracy claim, not a failure of the chip or its original demonstration.
It supports neither a speed claim nor a prediction of competition selection.

## What was fixed before evaluation

The [plan](../plans/diagnostic-pilot-plan.md), packet builder, common dispatch prompt
and [declaration](../../../results/diagnostic_pilot_declaration.json) were committed
at `4ec3801fa3d8a7c9c33b5c101a3a961b254530d4` before participant dispatch.
An independent prelaunch review checked 25 obligations, including source
bindings, packet parity, hidden outputs and negative scorer controls.
The authors already knew the historical driver outcomes; this preregistered
the evaluation, not the discovery of a previously unknown defect.

Two fresh agents per condition used no inherited conversation history and no
model/settings override. The configured parent model was inherited; the
collaboration interface does not expose an exact served-model identifier.
They ran in two waves, with no feedback, answer revision or replacement.
All four reported recognizing Zephyr-style APIs but not the exact historical
revision or bug. Those statements do not exclude pretraining familiarity.

Each received one packet, could read it once and write one answer, and had a
450-word explanation allowance. Actual prose lengths were 301/307 words for
baseline and 308/282 for breakpoint. All structured protocol self-reports
passed. Restrictions were instructions on a shared filesystem, not enforced
access controls; complete independent participant tool telemetry is unavailable.

## A capable baseline

Both conditions received the unchanged driver function bodies, device-model
source, decoded traffic, driver calls, model states, timestamps, immediate-ready
reference runs and an automatic alignment of the first differing ACK. The
common content was byte-identical. Baseline packets were 27,780 bytes;
breakpoint packets were 29,456 bytes, under the shared 40,000-byte cap.

The extra 1,676 bytes contained only four actual recorded disagreement,
hold, selection and expiry records. Neither condition received hidden control
outputs or the upstream fix explanation. First-pair answers were not inspected
by the organizer before the second pair was dispatched.

The visible cases covered a premature retry exit after scheduler oversleep,
successful retry with the corrected driver, successful normal scheduling and
a device that never became ready. Withheld controls covered normal scheduling
with the corrected driver, a delayed initial read, instant-model selection
after a short hold, and refusal of a stale proposal after a long hold.
All predicted outcomes and completed-read-attempt counts matched the saved
source-bound experiment records, including null for the aborted session.

The two main common traces came from ordinary fixed-model runs. The normal
and permanently busy controls used decoded observations from existing paired
runs with mediation metadata removed. Both conditions saw the same records.
This compared report views; it did not fabricate or execute new fixed-model
controls, or exercise a live hold/choose/retry interface.

## Interpretation and remaining uncertainty

The ordinary report already explained these cases adequately to these agents.
There is no basis here to say the breakpoint finds more defects, improves
diagnostic accuracy, saves developer time or increases the probability of an
award. The correct response is to retain this result and avoid those claims.

Four same-model agents on four closely related, explicitly classified cases
cannot establish equivalence across debugging tasks. The codebook, visible
device-fault parameter and nearby control predictions make a ceiling plausible.
The additional report fields also require more input. Effort and elapsed time
were deliberately not scored. No human productivity or hardware interoperability
was measured, and no uncertainty interval or statistical significance is claimed.

The original demonstrated contribution remains a time-aware peripheral
disagreement breakpoint with inspectable continuation and stale-choice refusal.
The [historical comparison](../../semantic-breakpoint-distinction.md) describes the prior art and scope. The pilot retained the original baseline and feature set. A live interaction study or later physical demonstration
would answer different questions.

## Reproduce and inspect

The completed result in the engineering checkout, `results/diagnostic_pilot.json`, retains all answers,
field scores, input identities and limitations. Raw packets, answer keys,
dispatch receipts and scores are under `build/diagnostic-pilot-01/`.
The [short reviewer walkthrough](../notes/reviewer-walkthrough.md) presents the existing
working demonstration without claiming this pilot showed an advantage.

To construct new packets from the existing verified reviewer evidence:

```sh
python3 tools/diagnostic_report_pilot.py prepare \
  --report build/reset-reviewer-01/result/eeprom/report.json \
  --output build/diagnostic-pilot-reproduction
```

Use the committed dispatch prompt and plan for fresh participants, preserving
their responses. To rescore the saved answers, extract the saved pilot archive
at its recorded repository-relative paths in a separate full checkout, preserve
the original `scores.json` under a different name, then run:

```sh
python3 tools/diagnostic_report_pilot.py score \
  --directory build/diagnostic-pilot-01
```

Scoring is deterministic for saved responses. Fresh model answers are not
guaranteed to reproduce. The scorer refuses an existing score file. Participant
path declarations refer to the original checkout; scoring in another checkout
will flag those declarations as mismatched. Do not edit historical declarations
to manufacture a clean new protocol result; inspect field scores separately
or conduct a newly declared trial.
