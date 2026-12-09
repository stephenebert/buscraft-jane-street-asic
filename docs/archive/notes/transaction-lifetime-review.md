# A legal short read must cancel a pending trigger

2026-10-04. Source-guided discovery and a separate downloadable-firmware repair.
Production RTL, earlier results and the current reviewer release are preserved.

## Confirmed failure in the original program

The original MCP recipe emits a GPIO edge after the third falling SCL edge of
the second data byte in a matching read. Once it recognizes the read address,
the 61-word program counts twelve clocks without checking whether that read
ended. A legal one-byte read can therefore leave a partially completed count.

The counterexample is a complete target pointer-write/read-address sequence,
one data byte, controller NACK and STOP, followed by another transaction. The
STOP and later transaction clocks complete the stale count. Our GPIO rises
during the next transaction's second address bit, before it can qualify as a
matching read.

Controller NACK followed by STOP or repeated START is legal I2C termination;
the MCP23017 also supports single-byte reads. See [NXP UM10204, section 3.1.6][nxp]
and the [MCP23017 datasheet, section 3.2.2.2][mcp]. This is not an arbitrary
mid-byte abort or intentionally malformed clock sequence.

The [frozen initial plan](../../../experiments/transaction_lifetime/plan.json) ran the
same four traces through both original implementations at the existing 100-kHz
cadence and source phase zero:

| Trace | Our original firmware | Existing Tempo comparator |
|---|---|---|
| Complete target read | Correct event | Correct event |
| Short target read, then idle | Correctly quiet | Correctly quiet |
| Short target read, then unrelated read | **Premature event** | Correctly quiet |
| Short target read, then full target read | **Premature event** | Correct later event |

Our incorrect edge is at 460,225,001 ps in both failing cases. In the last case,
the required later window is 845,000,001–850,000,001 ps; Tempo emits at
845,130,001 ps. The independent audit decodes all eight legal cases and 1,217
pin states, checks unchanged loaded programs and identical external traffic,
and rejects three corrupted-evidence controls.
The [original result](../../../results/transaction_lifetime_original.json) binds the
raw traces, source snapshots and audit. The first audit attempt rejected a
metadata lookup; its retained failure is not a failed hardware execution.

The earlier 112-case pass remains valid. It covered seven specified prefixes
and complete target reads. Its partial-STOP case ended before the pointer,
not after a qualified read had begun. This result expands the legal-traffic
contract and exposes an uncovered limitation. It does not invalidate prior
physical checks or prove the original program failed its frozen matrix.

## Separate repair within the same chip

The [new compiler](../../../experiments/transaction_lifetime/program.py) checks the
controller ACK after the first data byte before counting edges in the second.
A NACK returns to START search. Later traffic can no longer finish that old
count. The original full START recognizer is retained.

The repair fits 64 words by specializing pointer recognition. A successfully
matched write address leaves RX's low bit zero. The compiler checks the first
pointer bit directly, shifts the remaining seven into RX and compares their
value. It also removes a redundant wait for the pointer ACK's falling edge:
the following START recognizer already waits for SDA to become high first.
Neither change requires a new instruction or an ASIC modification.

This new compiler explicitly supports selected data byte 0 or 1. For the tested
pointer-MSB-zero recipes, these require 57 or 64 words. It does not silently
change the original compiler, which remains available with its earlier scope.
The MSB-one path has compilation checks and a source argument but is not
dynamically covered by these matrices; no exhaustive pointer-value claim follows.

The [separate repair plan](../../../experiments/transaction_lifetime/repair-plan.json)
requires the original 112 qualification cases, 24 transaction-lifetime cases
at both existing rates/phases with STOP and repeated-START continuations, and
84 native-handler regressions. Final execution and independent audit results
are recorded separately from the failed original program.

**All 220 repair cases pass the independent audit.** Every simulation completed
on its first attempt; no original source or failed trace was changed.

| Gate | Passing cases | Independently checked observations |
|---|---:|---|
| Original qualification matrix | 112 / 112 | 13,656 public pin rows; both recipes remain within their event windows |
| Expanded transaction lifetime matrix | 24 / 24 | 4,036 public pin rows; legal STOP and repeated-START recovery |
| Native handler regression | 84 / 84 | 336 decoded register reads; 38,940 whole-case pin rows |

The 33,516 native-segment rows are a subset of the last figure, not additional
observations. Three corrupted-evidence controls are rejected: a coherently
mis-timed event, a stale event after a short read, and a wrong native delivery
result. The old, intermediate and repaired historical handlers retain their
respective expected outcomes. Passing their regressions does not repair the
historical C defects; it faithfully reproduces them with the corrected trigger.

The [repair completion record](../../../results/transaction_lifetime_repair.json)
binds source snapshots, actual loaded programs, audit versions and preserved
earlier evidence. Native execution used its actual first passing qualification
receipt; the final provenance audit rechecks and records that receipt explicitly.
See the [reproduction commands](../../../experiments/transaction_lifetime/README.md).

## What this contributes

This is a concrete bug-to-regression example: legal traffic exposed a real
firmware limitation, and a small program can repair it within the existing
memory budget. The hypothesis came from source inspection. It was not found
by automatic fuzzing or reduction, and the failure cannot later be presented
as unseen by a tool developed using it.

Tempo handles the original four traces correctly. These results therefore
provide no superiority claim over Tempo or Loom. The proposed next capability
is [automatic production of small executable failure examples](verification-strengthening-review.md),
which requires its own implementation and competent comparison.

This experiment uses ideal digital wires and unchanged RTL; the native gate
uses historical handler excerpts with explicit shims, not a complete Linux
system. The two declared source phase offsets do not prove all internal
sampling phases or analog behavior. No new silicon or physical timing result
is claimed, and the candidate is not yet the packaged reviewer default.

[nxp]: https://www.nxp.com/docs/en/user-guide/UM10204.pdf
[mcp]: https://ww1.microchip.com/downloads/en/DeviceDoc/20001952C.pdf
