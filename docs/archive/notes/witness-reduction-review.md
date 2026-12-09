# Automatic reduction of a real firmware failure

2026-10-04. **The workflow now automatically reduces a legal failure history,
preserves its observed fault, and checks the smaller example against the
existing repair.** Both implemented reducers shrink the same unpadded history
from 81 to 45 clocked bits. This adds working failure-reduction automation to
the submission; the defect itself was already known from
[source inspection and directed testing](transaction-lifetime-review.md).

The [plan](../../../experiments/witness_reduction/plan.json) was frozen before
implementation and execution. The exact seed is the earlier
`short_then_unrelated` history: a target read at address `0x20`, pointer `0x0e`,
with one data byte and final controller NACK, followed by an unrelated two-byte
read at `0x22`. There is no added padding. The original 61-word firmware and
the existing 64-word repair run through the public loader on unchanged RTL.
This pilot executes digital resolved-wire traffic, with no physical hardware
or native driver execution.

The accepted ordinary audit (`build/witness-reduction-audit-01/ordinary.json`, not included)
and event-priority audit (`build/witness-reduction-audit-01/event_priority.json`, not included)
agree on this final history:

| Action | Complete legal traffic retained |
|---|---|
| Target short read | START; `0x20` write address ACK; pointer `0x0e` ACK; repeated START; `0x20` read address ACK; data `0x00`; controller NACK; STOP |
| Unrelated probe | START; `0x22` write address; address NACK; STOP |

It remains two actions, with three decoded frames instead of four. Clocked bits
include ACK/NACK clocks. The first action uses 36 bits and the probe uses nine.
The reduction removes 36 of the seed's 81 bits without changing the fault.

The independent raw-pin decoder observes exactly one persistent GPIO rise at
460,225,001 ps. It lies strictly between the probe's second address-bit fall
at 460,000,001 ps and its third rise at 465,000,001 ps. The preceding short
read has already ended with NACK and STOP, and no earlier event occurred.
The repaired firmware stays quiet on the same 45-bit history. The original
and repaired final traces contain 121 and 120 public-pin rows respectively;
the extra original row records the incorrect event.

Every strictly smaller single-operation neighbor is checked independently:

| Reduction of the final history | Clocked bits | Original firmware |
|---|---:|---|
| Delete the short read, leaving the probe | 9 | Quiet; passes |
| Delete the probe, leaving the short read | 36 | Quiet; passes |
| Replace the short read with an address-only NACKed probe | 18 | Quiet; passes |

Neither remaining action can be shortened under the declared grammar. These
three checks establish one-minimality under complete-action deletion,
two-byte-to-one-byte read shortening, and read-to-NACKed-probe replacement.
They do not establish a globally shortest waveform. The oracle also rejects
a coherently moved event outside the frozen fault window as `other_failure`,
a changed decoded payload as `invalid`, and a coherently inserted stale event
in the repaired trace as a failure. Those corruption controls use in-memory
copies of actual evidence.

The ordinary reducer applies subset/complement ddmin to whole actions, then
greedy grammar transforms in source order, restarting after each accepted
transform. It first shortens the unrelated read and then replaces it with a
probe. The event-priority reducer tries transforms at the observed failure
action first and reaches the probe directly. Both use the same grammar,
independent raw-wire oracle, size order and 40-replay limit, with separate
caches. All proposals in this two-action experiment preserve the original
addresses and use the same elementary operations.

| Recorded cost | Ordinary ddmin + grammar | Event priority |
|---|---:|---:|
| Search replays, including seed and rejected attempts | 10 | 5 |
| Search cache hits | 8 | 0 |
| Certification replays / cache hits | 0 / 4 | 0 / 4 |
| Repaired-firmware replays | 1 | 1 |
| Total actual replays | 11 | 6 |
| Total requests / cache hits | 23 / 12 | 10 / 4 |
| Search request elapsed time | 13.329 s | 3.138 s |
| Certification request elapsed time | 0.000120 s | 0.000120 s |
| Repair request elapsed time | 0.606 s | 0.619 s |
| Total run wall time | 13.968 s | 3.804 s |
| Final size | 45 bits, 2 actions, 3 frames | 45 bits, 2 actions, 3 frames |

Certification reuses each reducer's own already executed final witness and
three neighbors; its four cache hits are not four new simulations. Phase
times sum recorded request durations. Total wall time also includes run
setup and orchestration. Both runs and their independent audits passed on
their first attempt.

These costs describe one known development seed. Ordinary ran first, then
event priority, on the same host without controlling cold host or runtime
caches. The timing difference is not a performance result. The replay counts
show the effect of these particular search orders on this small seed; both
produce the same minimal result. This does not establish an algorithmic
advantage on unseen faults.

Compared with the [previously inspected Loom workflow](verification-strengthening-review.md),
this work now supplies an implemented automatic failure reducer and an
independently checked firmware regression handoff. That is a concrete addition
to our verification workflow. The earlier bounded source review found no
automatic reducer in the inspected Loom paths; this pilot executes no Loom
or Tempo code and does not re-evaluate their current capabilities. Reduction,
ddmin, legal grammar transforms and event-based search ordering are established
techniques. No new reduction method or overall superiority claim follows.
Automatic fault discovery, unseen-fault evaluation and a reduced native-driver
regression remain outside this result.

The [machine-readable result](../../../results/witness_reduction.json) binds the
plan, source files, run ledgers, actual loaded HEX, final raw CSVs and audits.
Each run exports the executable source used for its replay. The
[experiment README](../../../experiments/witness_reduction/README.md) gives commands
for new local reproductions.

The separate reviewer addendum (`build/witness-reduction-reviewer-01/README.md`, not included)
contains source, retained evidence and a reproduction script. Its
validation receipt (`build/witness-reduction-packet-validation-01.json`, not included)
records both reducers rerunning from the copied project sources, invoked from
`/tmp`: 17 fresh DUT replays, both independent audits accepted, the same
45-bit final history and the same replay counts. These are reproduction runs,
not additional discovery or comparison cases. The
464,728-byte archive (`build/witness-reduction-reviewer-01.tar.gz`, not included) was extracted
and all 364 manifest inputs verified. This check used the same laptop and
existing pinned Linux ARM64 runtime; it does not establish installation on a
fresh machine. The addendum remains separate from the existing reviewer
release.

A byte comparison against the
pre-experiment preservation manifest (`build/witness-reduction-preservation-01/before.json`, not included)
found all 813 recorded pre-existing files unchanged. Production RTL, both
firmware compilers, prior failure and repair evidence, and the existing
reviewer release remain intact. This addition does not replace that release
or change its default firmware.
