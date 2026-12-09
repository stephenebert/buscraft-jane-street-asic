# Firmware-change workflow comparison

September 25, 2026. Commit this plan and the exact declaration before building
the comparison or executing either workflow. Existing firmware behavior is
known. This is a constructed orchestration comparison, not a blind fault search.

## Question and ordinary comparator

Test whether automatic regeneration of contract-bound, independently replayable
evidence after firmware-only changes requires a distinct orchestration mechanism
beyond ordinary enumeration, assertions and serialization, given the shared
timing machinery. The full chip and timing method are not being replaced or
independently reconstructed in this experiment.

[UPPAAL Yggdrasil](https://docs.uppaal.org/gui-reference/yggdrasil/) establishes
model-trace-to-executable-test generation with user-defined backend code.
[pioemu](https://github.com/NathanY3G/rp2040-pio-emulator) establishes executable
program words, instruction-state iteration and cycle-counted tests. These
sources motivate a conventional wrapper, not a claim to have run UPPAAL or
ported this chip to RP2040. This comparison does not measure those products.

The baseline may reuse the instruction interpreter, protocol waveform models,
phase partition/bounds, case dataclasses and public-pin fixtures. Both workflows
get exactly the same chip, firmware and timing assumptions. The baseline must
not invoke the candidate analyzer, row aggregation, witness selection or bundle
producer. Implement enumeration, requirement verdicts, row aggregation and
plain JSON export separately. Exporting every enumerated case is allowed; no
compactness or runtime contest is implied. A detached consumer must work without
executing the instruction model or analyzer. Shared fixture code contains an
unused instruction reference class; it must never be consulted during replay.

## Fixed workload

The declaration contains four exact existing images in two firmware changes:

- SPI original to reordered: the existing 22-word reply images. Eight fixed
  bytes, high=5, low in [4,5], setup=1 core period and hold=1 core period.
- UART original to checked revision: the existing 16-word receive images.
  The same eight bytes, bit periods [480,497,520] in 3125 ps units, guard=64
  core periods. These sample the previously studied range, with both integer
  and fractional core relationships.

The ideal core period is 50 ns and input changes precede coincident core edges.
SPI enumerates phase zero and the open common-phase interval using its shared
affine bounds; whole-clock requirements ensure its failing bounds have concrete
representative witnesses. UART enumerates every existing event-order phase
cell. The manifest contains exact words and input-contract values, not verdicts.
Keep names stable within each protocol so the original-to-revised contract
change consists only of the firmware array. Existing larger historical grids
and the rejected real-STM32 story remain separate.

## Procedure and evidence

Freeze both wrappers before executing the first program. Invoke each through
the same generic interface for all four contracts, without editing wrapper,
adapter, model, fixture or RTL between revisions. Record before/after hashes
and exact firmware-word differences. Any repair must be documented and followed
by a fresh complete run; do not conceal failed attempts.

Compare operating-grid decisions, per-requirement failure counts, case counts
and SPI timing bounds. Replay the baseline's exported cases and the candidate's
own selected cases against fresh RTL. Check strict case identities, raw field
types, XML test completion and pin observations. Different replay-set sizes are
permitted and must be reported. Neither replay set proves the whole model.

Run each export in a fresh subprocess with model/analyzer imports disabled by
an import blocker, using only its JSON input, the consumer and public-pin
fixtures. The consumer must independently check required behavior using measured
pins and compare the declared observation. In the detached test environment,
remove the producer/model files and contract declarations from the copied source
tree. The original repository is preserved. Simulator dependencies remain.

Predeclared controls for each workflow:

1. Offer the original SPI artifact when the revised SPI contract digest is
   requested. Reject the stale identity before simulation; unchanged old
   evidence remains valid for its own old contract.
2. Alter the first exported SPI case's first expected setup duration by one
   3125 ps unit, recomputing internal hashes where present and preserving other
   payload fields. The fresh pin replay must reject that exact discrepancy.
   This is an observation control, not a claimed real-device fault or forgery.

Audit independent measurements, source stability, absent analysis dependencies,
control outcomes and complete declared coverage before interpreting results.
Retain all generated inputs and logs. A source/coverage/observation disagreement
invalidates that run. No wall-clock human effort is inferred from source lines,
agent time, runtime or zero code edits. Report setup code separately from
per-revision edits; sharing the timing engine is a major explicit concession.

## Rejection and stopping rule

If the conventional wrapper handles both firmware changes with zero per-revision
code edits, preserves the same bounded timing conclusions, exports replayable
evidence and passes both controls, reject the claim that this orchestration
requires a distinct new mechanism. Retain the implementation as useful
verification infrastructure and retire automatic refresh plus portable replay
alone as the originality lead.

A failed baseline is not evidence of originality. Diagnose the concrete failure;
do not substitute a weak baseline or infer human-effort advantage. Shared models
prevent this comparison from resolving originality of the underlying phase
reasoning, ISA or overall architecture. No matching workflow, no novelty proof,
and no competition outcome are assumed before measurement. Stop this comparison
after the declared decision; do not grow the chip to rescue the claim.
