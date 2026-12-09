# A narrow proposal after the architecture review

September 20, 2026 (UTC). The [byte-population experiment](byte-population-comparison.md)
now implements the bounded test below. This proposal is retained to distinguish
its algorithmic claim from the measured implementation results. It is not a
selected final chip or a claim of established worldwide novelty. The new
architecture candidates in [the paper review](architecture-search.md) did not
provide a stronger case. The existing causal representation retains a specific
contribution worth distinguishing from its earlier area and callback claims.

## The proposed contribution

Represent a population of simultaneously active, programmable open-drain
receivers by intervals of filter thresholds. Within the declared model, two
shared input-edge anchors determine the order of pending transitions. At most
two moving boundaries split the current interval partition. Cancellation
rebuilds successors that depended on a canceled event, and each interval's
translated pull-low phase becomes two aggregate endpoints. The resulting bus
feeds back into the same receivers.

The proposed benefit is to avoid an individual state-memory update at every
receiver's filter maturity. This is distinct from avoiding repeated decoder
computation, which an indexed engine with a tiny transition cache already does
well in our fixtures. The completed byte-state test finds 12.39–12.65% lower
estimated cell power at N=64 than context interning, at 34.60% more area. It meets the same unrouted
20 MHz setup and response model. Physical energy, routed timing and application
value remain unestablished.

The mechanism, its proof sketch and bounded independent tests already exist in
[causal-frontier.md](causal-frontier.md). It is not a newly discovered candidate
from this review. The correction is to retain its exact claim while rejecting
unsupported claims of efficiency.

## Exact scope

There are N receivers with consecutive integer thresholds 1 through N. Each
receiver uses the same threshold on both wires, the same initial context, a
pure programmable transition function and a common fixed output delay. There
are no independent timers, analog voltage models or participant-specific
external effects. All receivers coexist and their drives interact; these are
not alternative possible identities of one physical target.

Finite interval capacity is part of the interface. Fragmentation must report
failure explicitly. An output is valid only while the capacity and processing
deadline contracts hold. A physical implementation must use observed pad
samples, with sampling and output delays included in the reference model.
The older four-state kernel's separate external-release input is not a pad
interface. The byte-population experiment instead samples the resolved digital
pad and includes input sampling and output transport in its reference.

## Closest counterpart and the remaining distinction

[McDonald and Bryant's cluster scheduling](https://www.cecs.uci.edu/~papers/compendium94-03/papers/2000/dac00/pdffiles/16_1.pdf)
already groups differently timed symbolic events and splits groups to preserve
ordering. That paper's masks encode alternative cases. It is a direct
predecessor of sharing work across event times. It does not by itself establish
our complete restriction and construction for coexisting receivers coupled
through their aggregate drive. This is a bounded source comparison, not a
proof that no matching work exists.

The implementation comparator must be the best appropriate indexed variant
with two shared ages. Consider direct context storage, transition caching and
context interning; do not force expensive interning onto a small population
where direct storage wins. Count any allocation, reference counts, invalidation
and result-distribution machinery. Count the frontier's
interval manipulation, speculative contexts, cancellation and endpoint calendar
equally. Both use the same callback, program, samples and output deadlines.

A proposed lazy comparator storing `(range, anchor, A, B)` substantially
reconstructs the candidate. An equivalent implementation can be useful, but
calling it a baseline does not turn it into published prior art. It also cannot
settle energy or throughput without measuring its full costs.

## What the evidence already rules out

- The four-state, four-region kernel is not a compelling area result: it is
  85.1% larger than indexed at N=8 and only 2.78% smaller at N=64, while indexed
  has no region-capacity restriction.
- A two-entry indexed cache matches or beats callback counts in all 18 measured
  fixtures. Callback sharing is not a sufficient distinguishing advantage.
- Wider state does not automatically help: an indexed interner can share
  complete contexts too. Padding state would manufacture an advantage.
- The General Call witness demonstrates different decoded data and ACK
  masking. It does not demonstrate fault-free singleton transactions becoming
  an acknowledged, executed wrong command when combined.

These are substantive negative results. The corrected novelty assessment does
not reverse them or authorize describing the existing circuit as superior.

## The smallest useful falsifier

Use one programmable byte receive/echo workload with an eight-bit working
shift register, a retained received byte, bit counter and protocol phase. The
received byte must affect later output, so the live state is operational rather
than padding. This is a synthetic shared-address register target for exercising
the representation, not a model of a named commercial part or evidence of
customer demand.

Compare N=8 and N=64 with a four-region limit on the frontier. First require
agreement with an independently structured reference on observed samples,
receiver contexts, drive commands and resolved pins. Include clean traffic,
accepted/rejected glitches, cancellation, divergent bytes, reconvergence and
deliberate overflow. Preserve the indexed engine's greater capacity in the
reported comparison.

Before a new full-chip build, count every state/metadata access and schedule
the complete work against identical output deadlines. Reject the proposed
schedule if its required memory ports or processing cycles miss those deadlines.
Access counts with different widths and costs cannot reject or establish the
energy thesis. Any preliminary cost comparison must declare those costs. If
the schedule survives, map both complete
kernels, include clocking and switching activity, and compare area, timing and
energy estimates. Access counts alone are not an energy result.

This experiment can test one residual hardware advantage. It cannot establish
worldwide novelty or the usefulness of a large interacting population. A real
controller or broadcast-device testing use case is a separate gate before
selecting the mechanism as the entry's main purpose.

## Decision

The [subsequent application gate](receiver-population-application-gate.md) found
no compelling fit in its bounded search. Set this direction aside for the main
submission and preserve the implementation and findings as research.

The hardware result still supports this narrowly scoped representation as a
plausible contribution with a
measured energy tradeoff; the main architecture decision remains open. The byte
experiment gives the remaining hypothesis a concrete, partly positive result.
Its lower estimated power at N=64 does not erase the larger area and capacity
restriction. Require a concrete controller-testing application before extending
the main chip for this mechanism.

The [competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
invites distinctive functionality and design/verification approaches. It does
not require a new primitive or a capability impossible on an FPGA or host.
That supports assessing a useful specialization on its evidence. It supplies
no basis for predicting selection or calling this a likely winner.
