# One capacity-matched frontier comparison

Recorded before the P7 measurement, September 21, 2026. This is a bounded
follow-up to the completed readout experiment, not a new architecture search.

## Question and comparator

The completed R5 frontier / P6 interner comparison remains valid for its two
fixtures. It does not compare the full supported domain. Between raw changes,
two shared maturity boundaries can split at most two of R stored regions:
there are at most min(N,R+2) current context runs and therefore no more distinct
contexts. The interner computes both successors before mutation, releases both
old references, and then allocates both replacements. It needs no extra
persistent pool slots for those two combinational results. Thus P7 suffices
for the contexts of any nonoverflowing R5 execution under the existing model.
This is one-way coverage, not identical global fault behavior.

Measure the unchanged seven-context interner with the unchanged public loader
and selected-receiver snapshot interface. Compare with the recorded R5 result,
after verifying source, library, tool and artifact hashes. Preserve the earlier
report. Do not change RTL, callback programs, workload, clock gating, or flow.

The narrow contribution hypothesis is a compact representation of a dense,
coexisting receiver population with causal shared-bus feedback. The source
audit distinguishes that complete representation from STEED's same-node event
clusters; it does not establish first invention. This experiment tests one
practical tradeoff, not originality itself.

## Execution

Use N64, D2, L2, TW16 and the same 20 MHz IHP typical-corner flow. Replay both
existing fixtures against the independent explicit-receiver reference at RTL,
including all contexts and public readout. Map P7, check full-port and snapshot
setup paths, then run the existing mapped public-pin replay
for the disturbed-byte/recovery fixture only. Require identical snapshot
sequence and VCD start/end times to the earlier R5 run, zero unknown register
values, complete activity annotation and no setup diagnostics.

Separately preserve and replay a small capacity witness: all 64 callback words
are 0x1080, with host release/run-length pairs (1,17), (0,34), (3,36), (0,62),
(1,52). The independently simulated prediction is that five materialized
regions reach seven distinct current contexts at tick 152. R5/P7 should
complete; P6 should fault at 152. This establishes why the extra slot is
required; it is not another power workload or a proposed protocol application.

## Decision fixed before measurement

- Reject this implementation as an active submission lead if R5 costs more
  area and at least as much estimated power as P7 at the common deadline.
- If R5 saves estimated power, retain only the measured power-for-area
  tradeoff on this fixed task. A small difference is weak practical motivation,
  not a physical-power result or proof of originality.
- If equal-work, replay, source provenance or timing checks fail, the comparison
  is inconclusive; investigate the failure without treating it as a win.

No further workload sweep or RTL optimization follows automatically. All
results remain unrouted estimates, excluding clock tree, interconnect, pads,
metastability and physical glitch power. One deterministic Boolean power-up
pattern is used. The existing custom echo protocol is not addressed I2C.

Artifacts: `experiments/frontier_capacity_gate.py`,
`results/frontier_capacity_gate.json`, and the separate capacity witness.
