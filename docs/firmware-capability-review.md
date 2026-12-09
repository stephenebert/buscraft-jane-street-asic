# Firmware-independent response limits

September 21, 2026. Follow-up to the request to prioritize originality.

## Decision

Retain **firmware-independent capability reports** as a concrete verification
lead. The proposed user-facing distinction is: when a timing test fails, tell
whether rewriting the downloaded program could possibly fix it on this chip.
Our earlier checker examines particular program words. This experiment instead
quantifies over the entire immutable program image for two small response tasks.

This is a new working project capability and a provisional engineering
contribution. It is **not an established new formal method**, a general protocol
synthesizer, or sufficient evidence that Jane Street will select the entry.
The small demonstration is convincing about its bound; its broader practical
value and originality remain open. Do not substitute those unresolved questions
with more ordinary hardware features or a larger test count.

## Precise proposed contribution

For a declared input/response task, couple several executions of the actual
protocol-engine RTL to the same arbitrary downloadable image and common
initial state. Ask whether any image can satisfy every response obligation by
a deadline. If not, report an architecture limit rather than blame a particular
program. Supply concrete downloadable words and independent public-pin replay
at a demonstrated feasible deadline.

The report includes the real input synchronizer, instruction decoder, pin
values, output enables, memory capacity and digital resolved-pin feedback.
Its proposed value is an implementation-specific answer with executable
support. The actual question differs from checking whether one supplied program
meets a timing contract. The general idea of proving that no program exists is
well established.

## Closest primary sources

| Source | Existing result | What remains specific here |
| --- | --- | --- |
| [Denali, PLDI 2002, section 6](https://rjoshi.org/bio/papers/PLDI2002.pdf) | Within its represented expression space, encodes whether a target-architecture program computes required terms within K cycles; unsatisfiability rules out such a represented program. | Including this chip's actual pin synchronization, enables and downloaded ROM semantics, with a host-loaded response demonstration. No new optimality-proof formulation is claimed. |
| [Hu et al., 2019, pages 3 and 6–7](https://arxiv.org/pdf/1905.05800) | Proves unrealizability using finite input examples evaluated by the same nondeterministic program choices. Its worked example explicitly uses 00, 01, 10 and 11. | Our four-history construction is an application of that pattern, not an invented technique. The contribution hypothesis is the complete hardware-bound artifact. |
| [Unrealizability Logic, Example 2.5 and section 3](https://arxiv.org/pdf/2211.07117) | Provides no-program proofs over vector states using a common program. | Saved solver logs here are reproducible formal evidence; they are not independently checked proof certificates of the kind a separate proof checker would establish. |
| [HieraSynth, OOPSLA 2025, section 1](https://lsrcz.github.io/files/OOPSLA25.pdf) | Complete superoptimization can establish that no faster program exists under its target cost model. | Avoiding futile manual optimization is an established purpose, not our invention. |
| [Walkup and Borriello, 1994, sections 1 and 5](https://dada.cs.washington.edu/research/tr/1994/06/UW-CSE-94-06-04.pdf) | Processor/instruction/port timing governs whether an interface should be implemented in software or hardware. | Their scheduling and partitioning approach is not this specific shared-image RTL and replay package. That difference alone does not prove first invention. |

These sources reject the broad mathematical novelty claim. They do not
necessarily eliminate the value of a well-executed specialization for a
reprogrammable ASIC. The bounded search did not establish a prior implementation
of this exact complete artifact; absence from search results is not evidence
that none exists.

A second candidate screened in this pass was admission of whole pin-critical
regions only when their FIFO resources were available. It was rejected before
RTL: the [RP2040 datasheet](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf)
already provides programmable FIFO-level status and controlled PULL IFEMPTY
stall placement. With a dedicated FIFO consumer/producer, checking occupancy
and retaining ordinary ownership provides the proposed reservation. No distinct
mechanism was identified.

## The smallest fixed demonstration

The [experiment plan](firmware-capability-experiment-plan.md) was written before
implementation. P0 and P1 reveal a two-bit command in a prepared response slot;
P2 must actively drive their parity. Four executions receive 00, 01, 10 and 11.
They share all 1,024 program bits and all 147 initial execution/synchronizer
bits. Host controls are inactive during the slot, and no initial state may
encode knowledge of the future assignment.

Let e0 be the first core rising edge that captures the newly revealed inputs.
This is an explicit armed slot, not a claim about an arbitrary-arrival SPI
transaction or maximum protocol throughput.

| Edge | Earliest relevant event |
| --- | --- |
| e0 | The first synchronizer stage captures the input. |
| e1 | The second stage receives it. |
| e2 | An instruction can first inspect one fresh input bit. |
| e3 | A branch-selected instruction can drive a one-bit reply, or inspect the second bit. |
| e4 | The two-bit parity reply can be driven after two decisions. |

The ordinary hand argument predicts these bounds: input-consuming instructions
change PC or RX, not the pins in the same edge, and each such instruction
inspects only one input pin. A fixed pair of input histories cannot establish
the parity bound, because a program could inspect whichever one bit separates
that particular pair. The four coupled obligations cover the complete two-bit input domain; no minimality of that set is claimed.

The experiment uses the unchanged production RTL. Generated formal
instrumentation adds shared initial-state assumptions; the normal source is
not edited. The formal and replay harnesses use the same digital pin-resolution
expression. Success requires output-enable as well as the correct output bit.
Both nominal checks quantify over arbitrary common states, including unreachable
ones. This strengthens the impossibility result; a satisfiable model alone
would not establish a reachable implementation.

## Evidence and interpretation

The [runner](../experiments/firmware_capability_gate.py) writes
`results/firmware_capability_gate.json` when run. Its
formal obligations and independent replay distinguish three situations:

- A deliberately delayed parity program misses e4 for the two parity-one
  assignments, but works at e5: a demonstrated firmware scheduling problem.
- The prepared parity program works at e4 for every assignment in replay.
- The shared-image formal query excludes all programs that would satisfy
  all four obligations through e3: a limit of the declared architecture/model.

All five formal checks completed:

| Core and task | Deadline checked | Result |
| --- | --- | --- |
| Original core, one-bit reply | Through e2 | No common program/state satisfies both assignments. |
| Original core, one-bit reply | e3 | A satisfying common program/state exists. |
| Original core, two-bit parity | Through e3 | No common program/state satisfies all four assignments. |
| Original core, two-bit parity | e4 | A satisfying common program/state exists. |
| Diagnostic one-stage synchronizer, one-bit reply | e2 | A satisfying common program/state exists, moving the boundary as predicted. |

The original-core four-history impossibility check took 95.474 seconds in the
recorded full run. This is a reproducibility observation, not a controlled
performance comparison or a scaling claim.

The public-interface demonstration resets and loads all 64 words separately
for every case. It performs 130 acknowledged host commands per case, with no
host actions after START. There are 36 cases and 216 edge observations: parity,
one-cycle-delayed parity, and a single-bit control; four assignments; three
arrival phases, 10, 25 and 40 ns before e0 at a 50 ns clock. The delayed program
misses e4 in six cases. The runner independently checks all CSV case identities,
expected values, enables, host-command counts and timestamps.

The formal flow preserves unknown initial state and instruction memory while
exporting native SMT arrays. It checks assumption satisfiability as well as the
response assertions. An initial generic optimization flow incorrectly collapsed
unknown ROM behavior; the required later-deadline feasibility control caught
that vacuity. Those discarded results support no claim. The accepted flow uses
`formalff -ff2anyinit` before cleanup and restores ordinary FFs only for export.
A bit-blasted attempt and a Z3 array attempt timed out on the four-history
boundary; they were treated as inconclusive. Native-array checking with Yices
completed the boundary proof. The diagnostic one-stage synchronizer mutation
exists only in generated test material; production synchronization is unchanged.

This calibration agrees with a short conventional dependency/decision-depth
argument. Therefore it establishes the correctness and scope of the tool,
**not a new lower-bound algorithm or a uniquely discovered chip limitation**.
The method needs a protocol task whose feasibility is materially less obvious
before its practical advantage over ordinary engineering analysis is convincing.

## What the experiment can and cannot support

A defensible provisional pitch is:

> Our programmable protocol ASIC comes with response-capability reports that
> distinguish a slow firmware image from an impossible deadline on the actual
> engine, with executable examples at attainable boundaries.

Today that pitch must explicitly name the two supported response primitives.
No arbitrary protocol contract interface or automatic extraction of useful
input-history sets is implemented. No speedup, saved engineering time, physical
pad guarantee or broad originality has been measured.

The proof is bounded ideal-digital RTL reasoning. It excludes metastability,
variable synchronizer latency, pad delay and loading. Three within-cell replay
phases are not continuous or analog coverage. The initial-state quantification
cannot authorize a host to provide secret future inputs. The simulation is
public-pin RTL replay, not a physical-device experiment. A successful formal
log is not a separately checked DRAT/LRAT or theorem-prover certificate.

The next originality gate should be one genuine protocol-emulation contract
where this distinction changes an engineering decision and survives comparison
with ordinary dependency analysis and bounded synthesis. If the result remains
just a restatement of an obvious synchronizer/branch count, retain it as useful
verification infrastructure and retire it as the submission's lead. Do not
expand the chip merely to give the tool something to prove.

Reproduce from the repository root, using the existing bundled tools:

```sh
.venv/bin/python experiments/firmware_capability_gate.py
```

The runner fails closed on solver timeouts or missing evidence. A `--case`
selection runs only that named formal obligation and records a separate partial
report under `build`; it does not claim to repeat the full experiment.
