# A concrete verification target beyond the inspected Loom workflow

2026-10-04. This follows the request to make the submission stronger than Loom.

The target is **automatic generation of small, legal, executable failure
examples across firmware and protocol behavior**. That would be a concrete
capability to compare. It is not established by the current work, and it would
not by itself establish overall superiority of one chip or competition entry.

## What the public comparison establishes

At the inspected Loom revision, co-simulation rotates predetermined profiles
and seeds and records coverage. The inspected path does not feed uncovered
coverage back into its next input selection. It saves failing programs and
stimuli and supports replay; we found no automatic failure reduction in the
inspected co-simulation, generator, stimulus, host-plan or mutation-runner paths.
This is a bounded source observation, not a claim about every tool its author
may have. [Generation][loom-generation], [coverage][loom-coverage],
[failure persistence][loom-save].

The public workflow is substantial: differential checking, conditional formal
isolation, mutation feedback, and an open bug ledger. A surviving mutation led
to a real model/RTL disagreement. We did not rerun Loom's tests and should not
claim that coverage holes, some documented as unreachable, invalidate its
results. See the [full source review](github-verification-review.md).

## What we tried first

The [GPIO cut/replay experiment](causal-link-review.md) adds a useful check that
a demo exercises its intended connection. It completed twenty RTL/native cases
and exposed a deliberately seeded adapter bypass in both handler variants.
An ordinary directed-test comparator detected the same faults. This is a
supporting verification feature, not evidence that we have surpassed Loom.

## An unseeded failure to work with

Review of our retained 61-word trigger identified a missing transaction-lifetime
case: a matching read legally ends after one data byte, before the selected
second-byte event. Later unrelated clocks can finish the old counter and emit
the event. This hypothesis came from source inspection; no automatic discovery
claim is made.

The separately frozen eight-case experiment confirmed it. Our original firmware
passes two of four traces; the existing Tempo comparator passes all four. In
both failing traces, ours emits during the next transaction's second address
bit. The independent decoder checks completed bytes, ACK/NACK, STOP, ownership
and host quiescence. The exact evidence is in the
[transaction lifetime review](transaction-lifetime-review.md).

This is a real false trigger under an expanded legal-traffic contract, not a
planted mutation. It does not contradict the older explicitly bounded
112-case result: that matrix never included an early end to a qualified read.
An unchanged old firmware image and its failure remain available for regression
and future tool development. It cannot count as an unseen evaluation fault for
an algorithm designed after examining it.

A separate candidate firmware checks the controller's ACK before advancing to
the second data byte. It fits the existing 64-word memory without changing the
ASIC. Its independently checked repair results and limits belong in the linked
review; a compile or program-size check alone does not qualify it.

## What would establish the proposed stronger capability

Build a tool that accepts a protocol action grammar, a recipe and observable
correctness properties. It should find failing legal histories, reduce them
without changing the failure mechanism, and export actual loaded firmware,
pin traces and an independently checked runnable regression. For native-driver
claims the final witness must also execute the unchanged native code; a
resolved-wire fixture alone does not meet that stronger claim.

Use a capable structure-aware/stateful generator and a generator-choice reducer
as the ordinary comparator. Give it the same legal action space, observations,
failure oracle and execution budget. Measure real reproducible failures per
budget, expensive replays required and final witness size. Count failed
reductions and dependency-analysis cost. Freeze algorithms and conditions before
using faults not involved in their development. Do not pad a trace merely to
produce an impressive shrinking ratio.

Known techniques already cover much of this territory:

- [Hypothesis stateful testing][hypothesis] generates and reduces action
  sequences. Plain random input without shrinking is too weak a baseline.
- [RFUZZ][rfuzz] supplies coverage-directed RTL fuzzing.
- [GReduce][greduce] reduces generator executions to preserve input validity.
- [DEMi][demi] minimizes stateful reactive executions and handles replay issues.

Consequently, a new name for grammar-aware shrinking would not be a contribution.
The candidate contribution is the complete handoff from a protocol failure to a
small, independently checked program-and-driver regression, with a measured
benefit over the competent conventional workflow.

Reject a superiority claim if the ordinary comparator matches it, if failures
require illegal traffic or privileged access, if reduction changes the defect,
or if the final example cannot reproduce on the actual RTL. Better coverage
numbers alone are insufficient. These are prospective requirements; the
automated search/reduction system and its comparative evaluation are not yet
implemented by this turn's experiments.

[loom-generation]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/test/test_cosim.py#L1313
[loom-coverage]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/test/test_cosim.py#L1423
[loom-save]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/test/test_cosim.py#L1289
[hypothesis]: https://hypothesis.readthedocs.io/en/latest/stateful.html
[rfuzz]: https://github.com/ekiwi/rfuzz
[greduce]: https://arxiv.org/abs/2402.04623
[demi]: https://homes.cs.washington.edu/~arvind/papers/demi.pdf
