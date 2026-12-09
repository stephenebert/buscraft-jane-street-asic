# A precise population representation, with a weak practical tradeoff

September 21, 2026. **Keep the restricted representation as an originality
hypothesis; do not expand it into the main chip on the present evidence.** The
closest inspected papers do not supply the complete representation. The missing
capacity-matched comparison now shows 1.40% less estimated cell power for
64.96% more mapped area. That survives the declared rejection test, but is weak
motivation for spending the competition's limited area on this implementation.
Originality and a compelling application remain unestablished.

This supplements the [earlier review](independent-originality-review.md).
It preserves that experiment's valid R5/P6 fixed-workload result and corrects
any inference that P6 covers everything a nonoverflowing R5 frontier supports.
The [plan](../plans/frontier-capacity-experiment-plan.md) preceded this new measurement.

## The one contribution we could defend

> Represent a dense population of coexisting two-wire receivers using threshold
> intervals, each with one committed context and at most two provisional
> successors. Two shared edge anchors determine the live context without
> individual receiver-ID updates. Raw changes materialize the intervals and
> repair dependent successors; reducing their drives produces the common bus
> that feeds back into every receiver.

This is a candidate engineering specialization, not a claim to have invented
symbolic simulation, inertial filtering, cancellation, or interacting devices.
Its restrictions make it possible: consecutive integer thresholds 1…N; one
threshold for both wires of each receiver; identical initial state and fixed
program; pure context transitions without autonomous timers; common output
transport delay; discrete sampling; finite region capacity and timestamp range.

There is also an implementation distinction: the Python algorithm schedules
aggregate interval endpoints. The current RTL computes the aggregate from
regions and moving cuts every tick. It does not implement that Python endpoint
calendar in hardware. Neither implementation removes all per-cycle switching.

## What the primary sources actually establish

| Source | Published mechanism and boundary of this comparison |
| --- | --- |
| [STEED, DAC 2000, §§3–4, PDF pp. 2–5](https://www.cecs.uci.edu/~papers/compendium94-03/papers/2000/dac00/pdffiles/16_1.pdf) | A cluster combines events on one node with scalar times and disjoint symbolic input masks. Ordering and mask splitting preserve causality. Conservative scheduling waits for relevant predecessors or splits out the earliest event. It does not specify this affine interval descriptor or its speculative successor repair. |
| [AFTA, DATE 1998, §3 and Figure 4, PDF pp. 3–4](https://past.date-conference.com/files/proceedings/1998/pdffiles/04d_1.pdf) | The delay automaton recalculates remaining delay when input knowledge changes and again at expiry. This is prior art for inertia and reevaluation. The paper introduces symbolic waveform families, but omits their later extensions; it does not publish our complete two-successor repair descriptor. |
| [Ulrich and Lentz, EP0523231A1, Figures 2–4 and accompanying description](https://patents.google.com/patent/EP0523231A1/en) | Reference/difference execution shares matching behavior and reconverges after differences disappear. Its interacting domains form alternative combinations of parameter changes; experiments in the same dimension do not interact. This is substantial sharing precedent, without the frontier's reduction over all coexisting threshold participants. |
| [AADD, §§3.2–3.3](https://arxiv.org/html/1705.00519v1) | Affine expressions and conditional region splitting are established representations. Those ingredients alone cannot carry our originality claim. |

The following is **our derivation**, not a theorem attributed to those authors.
An event at `a + theta` has matured by time `t` exactly when `theta <= t - a`.
Ordering `a + theta` against `b + theta` cancels theta. Two anchors therefore
produce at most two new cuts in R intervals, giving at most `min(N, R+2)` live
context runs. For integer `b-a >= 1` and consecutive thresholds l…h,

```
union over theta=l…h of [a+theta, b+theta) = [a+l, b+h)
```

These are elementary reductions under strong restrictions. The complete
representation still needs two operations beyond substituting interval masks:

1. **Repair successors whose predecessors were canceled.** Starting at accepted
   pins `11`, the θ=3 test changes raw pins to `10` at tick 0, `00` at 1, and
   `01` at 2. A provisional SDA acceptance at 3 would arm the callback, making
   its SCL successor at 4 drive low. Tick 2 cancels the first acceptance, so
   merely deleting that event leaves the second context wrong. It must be
   rebuilt from the unarmed base. The existing focused repair test passes.
2. **Reduce across participants before feedback.** Using theta as an ordinary
   symbolic input describes alternative worlds with pointwise feedback. Here
   `D(t) = OR_theta drive(theta,t)` is broadcast to every receiver. STEED can
   simulate an explicitly instantiated wired network, but its same-node event
   clusters do not themselves provide sharing across all participant nodes.
   Common transport delay lets us delay the aggregate; already committed
   transport effects survive cancellation of future speculative plans.

This bounds the residual claim. It does not prove that another published
method lacks the same specialization, or that a straightforward extension of
one of these methods would not reproduce it. No new general cancellation or
feedback principle is claimed. A literal complete STEED specialization has
still not been implemented and compared.

## Why seven comparator slots are necessary

The existing interner has two shared wire-age counters and selects at most two
receiver updates each tick. It shares complete contexts, including nonadjacent
receivers, and does not replicate a timer or protocol engine per receiver.
Its allocator computes both new contexts from old state, releases both outgoing
references, then allocates the results. Intermediate occupied entries are
subsets of the final live set. The two result wires need no persistent pool
slots. Thus `P=min(N,R+2)` suffices within the nonoverflowing frontier domain.
This is a mathematical/code argument, not a machine-checked universal proof.

The new capacity witness (`results/frontier_capacity_witness.json`, not included) makes the
distinction observable. All 64 firmware words are `0x1080`: shift in data,
decrement the count, and keep outputs released. Host release/duration pairs
are `(1,17), (0,34), (3,36), (0,62), (1,52)`. With D=2/L=2, raw changes require
successively one through five materialized regions. At tick 152, two maturities
raise five distinct contexts to seven. Unchanged RTL confirms:

- R5 and P7 complete the 201-tick witness and match every receiver context.
- P6 reports capacity overflow at tick 152, including the expected output
  release, sticky fault and reset behavior.

P7 can also complete some histories on which R5 overflows. This is one-way
coverage, not identical fault domains. Their internal region-count diagnostics
have different meanings; the common public readout does not expose that field.
The witness establishes capacity, not an interesting protocol application.

## Demonstration and completed falsifier

The useful demonstration remains the custom echo population: a short clock
disturbance splits accepted histories while all receivers affect one bus.
Timestamped public snapshots show saved-byte cohorts `A2`, `A4`, and `A8`;
a fresh frame produces recovery to `69`. This demonstrates inspectable
population disagreement and recovery. It is synthetic digital behavior, not a
documented commercial-device failure or an addressed I2C implementation. The
conventional comparator produces the same behavior.

The new report (`results/frontier_capacity_gate.json`, not included) measures only the
missing P7 variant, using the unchanged loader, snapshots, RTL, programs and
flow. Earlier source, tool, library and generated-artifact hashes were verified
before reusing the R5 result. P7 passes both full RTL fixtures and the mapped
disturbed/recovery public-pin replay. All 70 mapped snapshots and the exact
5,817-cycle power window match R5. Every register is known, all power pins are
annotated, and full-port/snapshot setup checks pass at 20 MHz.

| Public loader and readout included | Mapped cells | Cell area, µm² | Unrouted minimum period, ns | Estimated cell power, mW |
| --- | ---: | ---: | ---: | ---: |
| R5 frontier, earlier verified result | 19,977 | 243,225.2 | 20.83 | 1.432521 |
| P6 interner, earlier fixed-fixture comparator | 9,344 | 140,248.0 | 9.51 | 1.415351 |
| P7 interner, new sufficient-capacity comparator | 9,899 | 147,446.9 | 10.05 | 1.452898 |

Against P7 the frontier has **64.96% more area and 1.40% less estimated cell
power**. Flip-flop output transitions are 31,881 versus 81,430 over that same
window. Fewer state changes do not translate into proportionate total power:
the model includes internal cell power and much state is still clocked.

The predeclared rejection rule required a loss in both area and estimated power
at the common deadline. That did not occur. We therefore retain the measured
tradeoff, without converting its small magnitude into a strong practical case.
The earlier P6 loss remains valid on its fixtures; the old bare-kernel P8 power
advantage remains a different measurement and is not substituted here.

These estimates exclude routing, clock distribution, pads, analog behavior and
physical glitch power. One deterministic Boolean initialization pattern is used.
The small difference cannot establish physical power superiority. No integrated
fit, routed timing, or tapeout readiness follows from this experiment.

## Decision and reproducibility

Preserve this as the single precise remaining originality hypothesis and a
reviewable demonstration. The supported result is the representation, causal
behavior, capacity argument and limited mapped tradeoff. First invention,
physical benefit, general protocol applicability and selection by Jane Street
remain unknown. On engineering judgment, do not spend more area or integration
effort on it now merely because it narrowly survives this gate.

The bounded review is complete. A future reason to resume should be concrete:
a useful target within the stated restrictions, stronger practical evidence,
or a primary-source comparison that resolves the remaining representation
question. No further workload sweep or architecture expansion is implied.

```sh
.venv/bin/python experiments/frontier_capacity_witness.py
.venv/bin/python experiments/frontier_capacity_gate.py
PYTHONPATH=experiments .venv/bin/python -m unittest \
  test_causal_frontier.FrontierTests.test_cancel_predecessor_recomputes_other_wire_successor
```

The capacity gate requires the preserved earlier readout build artifacts and
verifies their hashes. If they are absent, reproduce the earlier readout run
and review provenance before using its result; do not silently mix measurements.
