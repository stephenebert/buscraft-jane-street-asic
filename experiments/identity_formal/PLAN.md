# Candidate ownership formal rerun

Declared before solver execution on 2026-10-30. Rerun the existing
`formal_ownership` experiment against the identity/readback candidate top and
both actual loaders. Bind all three candidate RTL files, even though the core
is abstracted for these properties. Preserve original source guards, plans,
receipts and RTL in the checkout.

The separate runner snapshots the original inherited experiment, copies it,
and changes only (a) the copied plan's source identity/digest fields and
(b) the copied abstract core's new output ports. Extend the original 20-bit
unconstrained `anyseq` core-output bundle to 37 bits with independent
`program_read_data[15:0]` and `program_read_valid`. No relation to validity,
ownership, status, commands, reset or stored data is assumed.

All property files, instrumentation, solver scripts, per-attempt time limits,
induction bounds, six witnesses, host vectors, and two paired bug controls
remain unchanged. The copied inherited runner must pass its source guards
using the candidate-specific copied plan. Validate the exact allowed delta
before running; report rather than relax any property or solver requirement.

Acceptance: joint temporal induction with checked base case, all six existing
bounded witnesses reached, and each copied defect's expected counterexample
with its corresponding unmodified control passing. Retain source/model/tool
hashes, scripts, logs, vectors and counterexamples, including failures.

This proves the same scoped sampled ownership/route invariants for the new
loader/top under an overapproximated core. It is not proof of actual core
instruction readback, all firmware, complete chip, timing, CDC or physical pads.
