# A bounded application test for hidden recovery failure

September 22, 2026. Written before executing the study. This tests the user's
approved next step using the existing custom echo protocol and simulators.
No production or experimental RTL, protocol semantics, or earlier results change.

## Hypothesis and rejection rule

A clock disturbance can leave a population with different internal histories.
The proposed useful diagnosis requires more than different registers: after a
recovery sequence and a genuinely settled released bus, a subsequent legal
complete transaction must give a wrong public ACK or reply, and a specified
alternative recovery must fix it for the same history and next transaction.

Reject this application as motivation to revive the frontier if the bounded
study finds only stale internal values, visibly stuck wires, or failures that
disappear under the normal START already present in a complete transaction.
Changing the target callback to manufacture a failure is prohibited. If a full
new write overwrites damaged data, call that reinitialization, not recovery of
the old byte. A positive case must be reproduced by the conventional explicit
population model as well as the frontier; a disagreement between engines is
a bug, not a novel capability.

Before execution, source inspection predicts that this hypothesis may fail:
the unchanged echo START sets phase1/count7/releases outputs in every prior
phase, and eight input bits overwrite old saved/shift bytes. The model's special
partial-write STOP can arm a saved-byte reply without another START. That is
custom behavior, not an addressed I2C transaction.

## Fixed study

- N=64 consecutive thresholds, D=2 input ticks, L=2 output ticks, XOR=0,
  timestamp width16; same initial contexts and echo program for every receiver.
- Each host phase lasts H=N+D+L+2=70 ticks. A quiet qualification lasts
  Q=2H=140 ticks with both host wires released.
- Begin the existing `A5` echo waveform and insert the existing low-clock
  disturbance at `9H+H/2`, with widths 0 (clean control), 32, or 63 ticks.
  The last width extends beyond that high phase; it is an intentionally
  disruptive input, not a claimed timing-compliant extra clock.
- Interrupt the waveform at phase boundaries 10H, 20H, 32H, or 40H, covering
  receive, acknowledgment, transmit, and normal frame completion.
- For each of the 12 histories, compare three fixed recovery actions:
  release only; clock-low/data-low then clock-high/data-low then release
  (the existing STOP preparation); nine full released-data clock pulses
  followed by that same STOP preparation. Each ends with Q released ticks.
- Start a fresh, ordinary full `EchoHost.frame` carrying 00, FF, 69, or A5,
  separately from each identical recovery history. Total: 144 finite cases.
  Do not adapt the waveform, payloads or target firmware after seeing results.

The public idle predicate is that both resolved pads were high for all Q final
qualification ticks. Independently check at that boundary that sampled and
accepted pins are high, receiver drive commands and applied output are released,
and no timestamp fault occurred. Register inequality is diagnostic only.
After the subsequent frame, check every saved byte, the physical ACK and all
eight physical reply bits at the existing legal sampling ticks. A case with
visible stuck SDA is a failed recovery, not a falsely healthy bus.

## Independent controls and comparison

The unchanged explicit per-receiver deadline simulator and direct `step_echo`
semantics produce the study records. For at most six distinct representative
cases, compare every tick against the existing interval frontier using the
separate executable action-bundle interpreter. Choose deterministically: first
case, first qualified-idle case with differing contexts, first visibly stuck
case, first case with differing saved bytes, then up to two qualifying public
failures if any. Preserve the selected IDs and complete outcomes.

The frontier adapter may absorb D into its external stream and use output
latency L+D to reproduce sampled feedback. Physical pads must be reconstructed
from commands at t-L and compared separately at every tick. This is a simulator
coordinate adapter, not changed device timing or new RTL evidence.

An oracle sensitivity control flips one sampled reply bit in a copied correct
record: the evaluator must report the wrong reply. A copied wrong saved byte
must also be detected. These mutations test the evaluator, not hardware faults.
The START normalization argument will be checked independently against the
actual echo semantics; it is not replaced by a large arbitrary test count.

The conventional accurate population simulator must agree with the frontier.
This study makes no fresh area/power claim and does not require that the fixed
R5 implementation can store every studied history; record peak materialized
regions and distinct contexts so such limitations remain visible. No capacity
is silently increased in hardware.

## Interpretation and artifacts

Primary protocol references will distinguish bus release, transaction restart,
and preservation of stored data. No commercial-device or Linux regression is
claimed. A negative result rejects this application hypothesis under the stated
model, not the frontier's possible originality or all possible recovery bugs.

Artifacts: `experiments/population_recovery_gate.py`,
`experiments/recovery_frontier_adapter.py`, `results/population_recovery_gate.json`,
and a concise decision in `docs/population-recovery-review.md`.
