# Independent instruction and release checks on the 6×4 core

> **Earlier design · 6×4 at 40 MHz.** For the final design, see the [four-engine reference model](../../../test/build7_reference/README.md) and [layout and equivalence checks](../../current-release.md#physical-implementation).

<a id="independent-instruction-and-release-checks-on-the-current-core"></a>

This is the November 5 study on the 6×4 RTL. For the November 8×4, see the
[instruction and core proof results](../../../results/final_8x4_20261124/core-proofs.json)
and [RTL-to-netlist equivalence results](../../../results/final_8x4_20261124/full-equivalence.json).

The 6×4 diagnostic circuit passed the independent instruction replay and
the ownership, STOP and watchdog properties. Both checks bind its RTL. The
[receipt](../../../results/current_core_verification_20261105.json) binds the source,
raw logs, generated defect controls and retained unsuccessful attempts.

| Check | Result | What it covers |
| --- | --- | --- |
| Independent instruction model | 1,311,232 transitions pass | Every 16-bit encoding in 16 constructed states, every byte pair for ADD/XOR, every accumulator/polynomial pair for both CRC shifts, and all accumulator transfers |
| Control and readback boundaries | 32 pass | Release/reset priority, pause and expiry, invalid fetch and different running/host readback addresses |
| Deliberately broken cores | All 12 rejected by state mismatches | Fault release, branch/reversal, byte arithmetic/transfers, reserved words, fetch selection and readback masking |
| Current-source formal checks | 10 proof jobs pass, covering 9 distinct model/property checks | Ownership/loader gating, STOP, expiry, released-state closure, and countdown in PAUSE, WAIT, WAITPIN and byte operations with budget above one |
| Formal witnesses and controls | 13 witnesses and 12 counterexample executions pass | Six routing witnesses and seven actual-core scenarios; mutation executions include repeated defects across proof modes |
| Runner and observer checks | 42 pass | 30 replay-runner controls and 12 formal-preparation/trace controls, separate from the circuit checks |

## Additional boundary coverage

The [boundary follow-up](../../../experiments/current_core_followup/README.md) separately
checks all 512 RX copy/reversal inputs and twenty control/readback cases. It
rejects eight targeted defects covering disabled-watchdog wrap, crossed host
strobes, removed active-write guards and RX bit swaps. One additional transition
proof establishes that a disabled watchdog stays zero unless LIMIT executes;
the watchdog-wrap variant supplies its counterexample. These new checks preserve
the original replay and all old receipts. Their scopes overlap, so their counts
are not added to the table above.

## What this adds

The earlier broad current-core test compared the new circuit with preceding RTL.
That is useful for detecting changed behavior, but both versions could share a
mistake. This new oracle instead follows the documented numeric encodings and
uses integer arithmetic for byte operations. It does not import the production
assembler or use preceding RTL as its expected result. All execution registers,
output latches/enables, program-valid bits and core readback outputs are compared.

The encoding sweep has 177,008 legal and 871,568 invalid-in-state cases. LOOP
with a zero counter is among the latter, so these are not all reserved words.
The separate arithmetic sweeps prevent that large invalid space from obscuring
byte-data coverage. The tests also make the running PC and diagnostic host
address disagree, including disagreeing validity bits.

The old independent replay remains evidence for the frozen core. Its guide
incorrectly said that today's core was byte-identical. The
[historical reproduction guide](core-transition-replay.md) now selects the
matching historical source. Its source guard and old observations are unchanged.
The preceding accumulator-core formal receipt likewise retains its own source;
the new run supplies the exact diagnostic-circuit binding.

## What failed during migration

The old formal witness modules omitted the current core's two new output names,
so wildcard port binding failed compilation. Two unused wire declarations in
the copied witnesses fixed the interface without changing stimulus or assertions.

The next attempt passed the byte witness's assertions but failed its Python
observer. That observer expected the instruction at the PC even after STOP.
The diagnostic core correctly lends its fetch port to the host when stopped.
The observer now checks the recorded running/stopped selector and requires the
host address to remain 11 throughout the countdown. Corrupt active instructions,
stopped instructions, or the stopped address and instruction together are rejected.

All ten formal jobs, thirteen witnesses and twelve mutation executions passed
after those harness corrections. A final preparation after a comment correction
repeated the same checks with the final runner bytes. All four attempts remain
in the archive; the first two remain failures. No compile failure or unrelated
runtime error is counted as detecting a deliberately broken circuit.

The ten formal jobs include two executions of the same ownership model and
property set. Their proving options match; the later job requests more displayed
signals. Thus they represent nine distinct model/property checks. Countdown is
checked for PAUSE, WAIT, WAITPIN and byte operations when the budget is above one;
it is not a proof of every instruction's countdown behavior.

## Reproduce

The [instruction replay guide](../../../experiments/current_core_transition/README.md)
gives one command, tool prerequisites and the exact success markers. It needs
Python 3.10+ and Icarus; a source ZIP is sufficient. The
[formal guide](../../../experiments/formal_current_diagnostic/README.md) gives separate
prepare, run and verify commands using Yosys and Icarus. Each attempt uses a new
output directory and preserves its source, commands, logs and tool identities.

The saved packet is
`results/current_core_verification_20261105_evidence.tar.gz`, with an external
manifest and receipt beside it. Verify those hashes from a trusted checkout
before extracting. Its internal `MANIFEST.json` matches the external manifest;
every payload member has a byte count and SHA-256. Source snapshots and logs
are observations, not independent authentication of the receipt itself.

## Limits

Instruction states and synchronized inputs are constructed directly. This is
not a proof of reachability, every state or arbitrary programs. Formal ownership
abstracts core outputs; STOP/watchdog checks use the actual core with explicit
binary-state preconditions. Released-state closure does not prove accumulator
preservation. LIMIT can reload or disable the watchdog, and expiry needs a
continuing clock. These proof scopes complement the finite tests.

The replay's 10 ns clock is a scheduling choice, not a frequency qualification.
Inherited formal witnesses retain 50 ns; the byte witness separately checks
25 ns. The local tool installations were reused. No new Linux boot, hosted
implementation run, SDF simulation, board measurement or silicon result is claimed.
The independently audited hosted build and application evidence remain separate.
