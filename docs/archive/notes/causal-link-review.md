# GPIO cut and replay: a verification integration trial

2026-10-04. Local digital simulation only. Production RTL is unchanged.

**The experiment adds a useful check of the demonstration's causal wiring. It
does not establish a new causal-testing method or superiority over capable
directed fault injection.** The exact result and audit are bound in the
[completion record](../../../results/causal_link.json).

## Question fixed before execution

Can an otherwise passing chip/peripheral/driver demonstration conceal a
simulation shortcut around the connection it claims to exercise? The
[predeclared plan](../../../experiments/causal_link/plan.json) tests one concrete
example: a peripheral adapter reads the ASIC's source GPIO directly, bypassing
its intended recipient-side input. Normal connected operation cannot distinguish
the two signals. Disconnecting the intended path should distinguish them.

This fault was deliberately constructed. We did not discover a new defect in
the production ASIC, Linux driver, or an external project.

## What was executed

Twenty cases use unchanged RTL, actual firmware loading, the existing bounded
MCP23017 peer and compiled historical native Linux IRQ-handler excerpts. The
handler variants are the old implementation and the complete upstream repair.
The 57-word late-event program drives a GPIO edge during an INTFB read; 4- and
5-word programs provide no-event and early-event live controls. The core runs
at 20 MHz with one controller cadence and phase.

There are twelve ordinary live cases: three event conditions, two handlers and
two adapter variants. Eight further cases apply cut and replay to the late-event
condition. A cut disconnects the source and holds only the peripheral-facing
input low. It leaves the source output, source-side feedback, host programming
and legal I2C controller activity intact. Replay drives that input from the
corresponding actual live GPIO recording, using an explicit arming-time offset.

For the late-event condition, the observed effects are:

| Adapter and intervention | ASIC output rises | Recipient rises | Peripheral IRQ asserts | Old / repaired handler notifications |
|---|---|---|---|---|
| Correct, live | Yes | Yes | Yes | 0 / 1 |
| Correct, cut | Yes | No | No | 0 / 0 |
| Correct, replay | Yes | Yes | Yes | 0 / 1 |
| Bypass fault, live | Yes | Yes | Yes | 0 / 1 |
| Bypass fault, cut | Yes | No | **Yes: dependency violation** | 0 / 1 |
| Bypass fault, replay | Yes | Yes | Yes | 0 / 1 |

The old handler produces zero notifications with or without the cut. Its
notification count alone therefore cannot demonstrate dependence. Peripheral
GPIO, capture and IRQ effects, independently decoded read values, native
request/reply records and final state supply the necessary observations.

Replay restores the corresponding live timing-independent downstream outcome
vector; recipient edge offsets are checked separately against the recording. It is a
restoration control, not independent proof that the recorded connection caused
that outcome: the bypass also passes replay because the real source follows
the same schedule. The cut supplies the discriminating evidence.

## Interpretation and comparator

Ordinary live checks include independent pin decoding and native-driver outcome
checks. Both adapter variants pass them in all twelve live cases. The new cut
exposes the bypass in both handlers while complete I2C transactions still run;
a bus error, crashed handler or source-hash mismatch does not count as detection.
The final independent audit checks 93 decoded register reads and 9,263 recorded
pin states across twenty legally completed cases. Four deliberately corrupted
evidence samples are rejected, including a wire-timing distortion and false
replay alignment. Swapping the adapter labels leaves both the correct and
faulty classifications unchanged: the verdict comes from observed behavior.

A separate, ordinary table of expected effects receives the same intervention
cases and observations. It reaches the same decisions. This is a competent
directed fault-injection comparison using shared experiment infrastructure,
not a stock-tool benchmark. The result supports adding this sensitivity check
to our evidence. It does not establish better detection, less engineering work
or faster debugging than that conventional approach.

The acceptance plan and original implementation were not changed to obtain the
result. Run and audit attempts, including audit-development errors, are retained
and distinguished in the completion record. The first full simulation completed
all twenty cases; the independently developed evidence auditor is separate.

## Originality assessment

[Clark, Foster, Walkinshaw and Hierons, ICST 2023][causal-paper] directly cover
causal-graph metamorphic testing, fixing mediators to block causal paths and
testing structural faults. Their work is a close predecessor, not merely a
distant analogy. Our cut and bypass mutation fall within that established
framework. Recorded replay and digital hardware/software co-simulation also
have established uses; their names do not create a new method.

The concrete engineering contribution here is an explicit recipient-side
intervention boundary, retained ASIC-side feedback, provenance-bound replay
and an audit spanning actual RTL pins, peripheral side effects and authentic
native handler paths. This is a useful, potentially distinctive application
and integration. It is one manually selected link, with no demonstrated
automatic test generation or reuse on a second system. First invention and
general verification advantage are unestablished.

The [public-project review](github-verification-review.md) applies the same
standard to competitors. Loom has a creative, substantive workflow using known
techniques; its mutation feedback found a real model/RTL disagreement. Our
single seeded adapter fault is weaker evidence of discovery power. Tempo adds
traceable model, formal and gate evidence. We should credit those strengths.

**Recommendation:** retain this as a concrete verification feature, with its
negative comparator result. Describe what it checks and the fault it exposes;
do not promote it as an invented causal-testing theory or an award prediction.

## Scope and reproduction

This is the retained autonomous application fixture, not a fresh verification
of the newer 61-word reviewer application, gate netlist or physical layout.
The peripheral is a configured digital subset and the native code comprises
handler excerpts with explicit transport/mutex/IRQ-service shims. It is not a
complete Linux system, analog model, board measurement or silicon experiment.
Finite success does not prove universal causal dependence or bus correctness.

Use the [experiment README](../../../experiments/causal_link/README.md) for commands,
runtime prerequisites and licensing. The existing release remains unchanged;
this addition has not been folded into a new clean external reviewer package.

[causal-paper]: https://eprints.whiterose.ac.uk/id/eprint/195317/1/CITCOM_2022_ICST%20%284%29.pdf
