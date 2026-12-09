# Independent ideas and a narrower population-engine claim

September 21, 2026. This review follows the requested order: the independent
brief and official competition page first; three candidates recorded before
reading the handoff; then existing research and primary-source challenges.
The experiment was declared in
[a separate plan](../../independent-originality-experiment-plan.md) before building.

**Result:** this pass did not establish an original, practical centerpiece.
The three fresh claims have close predecessors. The remaining population
specialization completes a useful demonstration, but its minimum completing
implementation loses the declared area/power comparison on that workload.
Keep the research and readout harness; do not lead the entry with this result.

## The three independent candidates

| Candidate and proposed demonstration | Strongest primary counterexample | Decision |
| --- | --- | --- |
| Explore adjacent-cycle input capture choices and show two short traces whose firmware outcomes differ. Demonstrate a UART or I2C timing boundary missed by a fixed capture model. | [Kapschitz and Ginosar, section 5](https://webee.technion.ac.il/people/ran/papers/FV_of_Synchronizers_24may05.pdf) explicitly models old/new capture nondeterminism. [Cadence US11892504B1](https://patents.google.com/patent/US11892504B1/en) additionally describes narrowing injection causes and displaying related counterexamples. | Reject the broad originality claim. Exact-program integration could fill a verification gap, but the proposed mechanism and presentation have predecessors. |
| Start a hold interval when an observed pin reaches its requested level; report early departure. Demonstrate clock stretching without shortened I2C HIGH time. | [Raspberry Pi's official I2C PIO program](https://github.com/raspberrypi/pico-examples/blob/master/pio/i2c/i2c.pio) uses `wait 1 pin, 1 [4]` after releasing SCL. [Microchip UTMR TB3264, section 2.3.1](https://ww1.microchip.com/downloads/aemDocuments/documents/MCU08/ApplicationNotes/ApplicationNotes/Using-the-Universal-Timer-(UTMR)-Module-Technical-Brief-90003264B.pdf) supplies input-triggered timing, threshold notification and pulse-end capture. | Reject. Both the generation and early-termination monitoring behaviors have direct predecessors. A new instruction name would not supply a distinct mechanism. |
| Compile a counterexample into event-triggered tester actions and reproduce the fault across declared clock phases and stalls. | [UPPAAL TRON](https://uppaal.org/features/#tron) performs online timed testing and can replay recorded environment models; [adaptive test strategies](https://arxiv.org/pdf/1809.01607) react to implementation behavior. [Yggdrasil](https://docs.uppaal.org/gui-reference/yggdrasil/) already generates executable tests from model traces. | Reject reactive replay as the invention. A tester-admissibility checker remains a possible integration, not an established original contribution. |

These rejections do not mean the functions are useless. They mean their
demonstrations would substantiate familiar capabilities. Capture injection
also needs a realizable timing abstraction: forcing a digital capture choice
does not reproduce physical metastability. Retiming a counterexample can remove
the defect, so replay must check its applicability rather than promise success
under arbitrary phase/rate changes.

## One precise remaining candidate

The best remaining hypothesis is the **existing receiver-population hardware
specialization**, not a fourth independently invented idea:

> Replace individual filter-maturity state updates in a simultaneously active
> two-wire receiver population with two shared moving threshold cuts. Each
> interval retains a committed base and at most two provisional successors;
> raw changes repair canceled dependencies, and reduced pull-low intervals
> produce the shared bus feedback.

This says what is potentially distinctive. It does not claim a new theory of
symbolic simulation, universally lower area/power, or a previously unknown
protocol bug. The proposed contribution is a restricted, programmable hardware
realization of that complete representation.

Its restrictions are central: consecutive integer thresholds; the same
threshold on both wires of each receiver; identical initial contexts and
programs; pure transitions without autonomous receiver timers; common output
transport latency; discrete sampling; finite region capacity with an explicit
fault. It represents coexisting receivers, not alternative possible versions
of one receiver. General simulators can represent that interacting network too.

## What the closest sources already give us

| Source | Established ingredients | Residual issue |
| --- | --- | --- |
| [STEED, DAC 2000, sections 3–3.2](https://www.cecs.uci.edu/~papers/compendium94-03/papers/2000/dac00/pdffiles/16_1.pdf) | Event clusters with disjoint symbolic masks; shared consequences; ordering predicates and splitting; support for feedback. | Its published scalar-time/mask structure does not give this exact bounded hardware descriptor. Much of the cut arithmetic follows immediately by specialization, however. |
| [AADD, sections 3.2–3.3](https://arxiv.org/html/1705.00519v1) | Affine parameter expressions, conditional branching and shared symbolic representations. | Neither affine deadlines nor splitting threshold ranges is a defensible standalone invention. |
| [AFTA, DATE 1998, section 3 and Figure 4](https://past.date-conference.com/files/proceedings/1998/pdffiles/04d_1.pdf) | Symbolic timing families, inertia, and reevaluation of pending effects when inputs change and at expiry. | Rebuilding the frontier's dependent successor is representation-specific, but causal repair itself is established. |
| [Ulrich and Lentz, EP0523231A1, description and Figures 2–4](https://patents.google.com/patent/EP0523231A1/en), published 1993 | Shared reference execution, explicit differences, merging after reconvergence, and interaction between parameter domains. | This fuller related primary disclosure supplements the handoff's abstract-only concurrent-simulation reference. It does not specify the two-anchor hardware descriptor, but reinforces that sharing related and interacting experiments is established. |

A particularly strong objection can be written down without implementing a
new simulator. **This is our derivation from STEED, not a result its authors
claim for this chip.** For a receiver parameter theta, compare a cluster event
at `a + theta` with a new raw event at `t`. With maturity-before-raw ties, the
mature mask is `theta <= t - a`; chopping the mask becomes an interval cut.
Comparing `a + theta` with `b + theta` cancels theta. Thus two anchors imply
at most two new cuts, and hence at most `R + 2` live runs. The elementary union
of consecutive translated pull-low intervals supplies the endpoint reduction.

That derivation substantially weakens an algorithmic originality claim. The
remaining hypothesis is the complete lazy hardware realization, including
repair and feedback, with a useful measured tradeoff. A bounded search failing
to locate that exact combination is not proof of first invention. A literal
affine-cluster specialization could still reproduce the whole representation;
that source-comparison experiment remains unperformed.

Current competition implementations offer useful context, not a novelty test.
At inspected HEAD `30389e5`, [BitLoom](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/src/project.v)
has three explicit sequencers and shared selectable input conditioning.
At `621f432`, [GP_PAE](https://github.com/sjrai007/gp_pae/blob/621f4326131681d3d76320b83e9d14375961ce3a/hardcaml/lib/core.ml)
instantiates four sequencers with ordinary register contexts. Their inspected
core sources do not implement this threshold-population representation. That
does not show that their programmable machines cannot reproduce a small
population or that no other entrant has a related design.

## The useful demonstration and its falsifier

The fixed demonstration loads the existing custom echo program into 64
coexisting receivers. A short clock disturbance separates their accepted
histories, their outputs share the same resolved bus, and a fresh frame tests
recovery. Host-visible, timestamped receiver snapshots reveal internal
disagreement that a single aggregate reply cannot describe. The competent
indexed/interner comparator must produce the same behavior. The feature is
not made distinctive by giving the comparator incorrect bytes.

The independent reference predicts the following concrete sequence, which
the new port-level experiment must check rather than assume:

| Tick | Observation |
| --- | --- |
| 665–696 | The fixed host inserts its 32-tick low-clock disturbance into the `A5` frame. |
| 1128 | Six contiguous complete-context runs coexist, while moving cuts need not all be materialized as stored regions. |
| 1270 | A raw-input change requires five stored regions; the four-region frontier must report overflow. |
| 1400 | Receivers 1–3 have saved `A2`, 4–35 have `A4`, and 36–64 have `A8`. The host releases the data wire, but the population holds it low. |
| 4266 | All 64 receivers have saved the recovery frame's `69`. |

These are sample ticks under D=2/L=2, not measured pad timings. In particular,
the 1270 overflow tick differs from older D=1 fixtures. The meaningful host
demonstration is to read timestamped contexts from the three disagreeing
cohorts while they execute, then observe recovery and the echoed `69` on the
resolved pin. Sequential snapshots do not claim simultaneous observation.

The [predeclared experiment](../../independent-originality-experiment-plan.md)
asks whether the smallest completing frontier still has a practical resource
case once readout is included. It deliberately uses the previously failing
fixture unchanged, a normal-operation control, the interner and direct indexing.
An independent pre-measurement review required minimizing interner capacity
as well as frontier capacity; the old eight-entry pool is not assumed optimal.
The experiment rejects functional disagreement, an implausible cell
budget, or a measured loss in both area and estimated power. It does not
reinterpret the old four-region estimate as a result for the completed variant.

## Completed experiment

The [runner](../../../experiments/frontier_readout_gate.py) and
machine-readable report (`results/frontier_readout_gate.json`, not included) now complete
functional checks, mapping, unrouted setup analysis and cell-power estimation.
The original kernels, main chip, old measurements and unrelated work were
preserved. The new wrapper is a standalone experiment, not an integrated
replacement for the general-purpose competition core.

The five-region frontier, six-context interner, historical eight-context
interner and direct indexed engine all complete both fixed traces. Four regions
fault at tick 1270; five interner slots fault at tick 1128. Both undersized
implementations release their outputs, expose a sticky fault, and clear on STOP.
These boundary controls establish the minimum capacities for these fixtures.
They do not establish identical supported-program sets: a five-region frontier
can represent up to seven current runs between raw changes, which may exceed a
six-slot interner on other inputs.

Each completing wrapper yields 70 live snapshots on the disturbed frame and
299 on the clean control. For example, the public readout reports receiver 1
holding `A2` at tick 1346, receiver 64 holding `A8` at 1429, and receiver 35
holding `A4` at 1595. The later clean frame and resolved reply recover to `69`.
The snapshot timestamp is checked against the actual capture acceptance edge,
not trusted to choose its own oracle. Selection changes and multi-byte reads
leave the captured tuple intact while the population continues executing.
Rejected live program/XOR writes, sticky host errors and restart are checked too.

Across six variants and two fixtures, the separate kernel checks compare
11,156,352 receiver contexts on valid ticks, and the public wrapper checks
2,104 valid snapshots. Three mapped gate replays additionally reproduce the
disturbed/recovery trace and its complete 70-snapshot sequence. These are finite
digital checks, not universal correctness or analog evidence.

| Completing N=64 design, including host/readout | Mapped cells | Cell area, µm² | Unrouted minimum period, ns | Estimated cell power, mW |
| --- | ---: | ---: | ---: | ---: |
| Frontier, R=5 | 19,977 | 243,225.2 | 20.83 | 1.432521 |
| Interner, P=6 | 9,344 | 140,248.0 | 9.51 | 1.415351 |
| Direct indexing | 15,966 | 270,720.0 | 6.42 | 3.274331 |

The frontier uses **73.43% more mapped area and 1.213% more estimated cell
power** than the completing six-slot interner. It improves on direct indexing's
area/power, but that is the weaker comparator for this workload. The standalone
frontier remains below the rough 24,000-cell planning gate; that does not show
that it and the main core fit, route or close timing together.

All three new mappings retain all 640 reachable writable instruction bits and
the host readout. Setup checking reports no diagnostics, including missing
clocks or unconstrained endpoints. A separate report explicitly times snapshot
capture: worst setup slack is 45.3608 ns for the frontier, 47.1633 ns for the
interner and 47.7103 ns for direct indexing at a 50 ns clock. Overall setup
slacks are also positive. Hold checks and routed timing are not established.

The power comparison uses the same 5,817-cycle interval at 20 MHz: the
5,810-tick fixture plus completion of the last snapshot and STOP. Configuration
loading and rejection controls precede this window. The runner requires
identical absolute VCD bounds, snapshot counts and snapshot-sequence hashes.
Every mapped flip-flop output is observed, with zero unknown Q values and zero
unannotated power-analysis pins. One disclosed deterministic Boolean power-up
pattern is used; this does not prove convergence from every power-up state.

Power is an ideal-clock, zero-delay, unrouted Liberty estimate. It excludes
clock-tree distribution, routing, physical glitch power and pads. The small
1.213% difference cannot establish a physical or universal power ranking.
It does, however, fail the predeclared estimated area/power gate for this
completed workload. The old four-region/eight-slot comparison remains a valid
separate measurement; its favorable percentage does not transfer here.

## Recommendation and what remains unknown

Reject this implementation's present resource case as the entry's lead.
The useful result is now concrete: we have a completing population demonstration
with externally readable evidence, an appropriately strengthened ordinary
comparator, and a reproducible negative result. None of those establishes
originality by itself.

The narrow representation claim remains a research hypothesis. Its arithmetic
has a straightforward derivation from published methods, and the literal
affine-cluster comparison is still open. Other workloads, implementations or
capacity requirements could change the resource comparison; this experiment
does not reject every possible population engine. It supplies no basis for
predicting competition selection.

Reproduce from the repository root using the already documented pinned tools:

```sh
.venv/bin/python experiments/frontier_readout_gate.py
```

`--functional-only` runs the digital checks; `--skip-power` still maps and
checks setup timing. `--reuse-mapping` verifies saved mapping inputs/artifact
hashes before reusing those netlists. The report lists the stages requested,
source/tool hashes, exact parameters, observations and measurement assumptions.
