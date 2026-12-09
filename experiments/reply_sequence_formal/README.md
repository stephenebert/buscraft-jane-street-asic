# Reply-sequence decision checks

This experiment checks the 84-word, three-frame reply program against the actual
Buscraft core. It adds formal assumptions and assertions to a captured copy of
`src/flex_core.v`; it does not replace the core with an abstract state machine or
change production RTL.

The useful question is narrow: once the firmware reaches one of its abort or
final-bit decisions, can it change the stored frame index incorrectly?

## What the checks establish

| Check | Scope |
| --- | --- |
| Index write sites | Three SAT steps from arbitrary binary execution state, with the fixed program and host controls inactive. An index change must follow the restart write at PC 1 or commit write at PC 81. |
| CS abort | Each of the 14 abort branches starts at its stated checkpoint with index 0, 1 or 2. Deselection preserves the index and reaches the released wait state. |
| Final-bit decisions | Bounded schedules exercise final-bit abort, completion while SCLK is high or low, and an extra clock. Completion advances once; index 2 holds; abort and extra clock retain the index. |
| START | A stopped checkpoint with arbitrary initial index clears to index 0 and reaches the released wait state. |
| Sensitivity controls | Three altered firmware images must fail the same relevant properties: omitted advance, abort committing, and extra clock committing. |

The 21 positive jobs use 3, 16, 48 or 64 SAT steps. Every positive job also needs
satisfying covers, including each valid initial index for the decision checks.
There are 62 covers in total. Each command has a 120-second timeout. A timeout or
missing cover fails the run; there is no automatic retry.

**These are conditional bounded lemmas, not a proof of every complete SPI
transaction.** The abort and final-bit jobs begin at internal checkpoints. A
separate directed RTL witness shows that normal execution can reach them, but
that witness does not establish an invariant connecting every possible external
edge history to the right checkpoint. In particular, these lemmas alone do not
prove that every possible transaction with fewer than 32 external edges preserves
the index.

The formal event times range over core steps 4 through 8, 20 through 24, and 36
through 40. Those are chosen decision schedules, not arbitrary stalls or a claim
about supported SPI speed. The formal program store is a precondition. Reset and
host writes are disabled except for the explicit START job. Binary SAT semantics
exclude metastability and unknown-state behavior.

## Directed RTL witness

The companion test resets the unmodified core, uploads the production image
through its normal core programming ports, and starts it. At a 25 ns core clock
and 3.2 us SPI half-period, it sends 31-, 0-, 32-, and 33-edge requests, valid
retries, and a hold-last read. A watchdog expiry followed by START checks restart.
It does not force internal state.

The auditor independently counts external SCLK edges and decodes SO from the
recorded pin trace. It checks the literal expected reply words, index changes,
output release, stopped expiry state, and restart. It records the abort and
completion checkpoints for all three indices, and the extra-clock checkpoint
for index 1.

This is a **core-port witness**. It bypasses the chip serial loader and top-level
pin routing. The separate Linux acquisition experiment covers the full chip
fixture, public loader, Linux driver and buffered application. Neither test is a
silicon measurement.

## Run locally

Use the same Yosys and Icarus installations as the project's other local formal
experiments. Preparation captures the exact executable hashes as well as source,
firmware, assumptions, generated models and solver scripts. Choose a fresh output
directory for every attempt.

```sh
python3 -B experiments/reply_sequence_formal/run.py prepare \
  --output build/reply-sequence-formal-check \
  --yosys /absolute/path/to/yosys \
  --iverilog /absolute/path/to/iverilog \
  --vvp /absolute/path/to/vvp
python3 -B experiments/reply_sequence_formal/run.py run \
  --output build/reply-sequence-formal-check
python3 -B experiments/reply_sequence_formal/verify.py \
  --input build/reply-sequence-formal-check \
  --output build/reply-sequence-formal-check/verified.json
```

The offline verifier checks the source and model identities, raw solver outcomes,
all cover witnesses, mutation counterexample mechanisms and decoded RTL trace.
It does not run a solver or simulator. Evidence contains the captured runner and
source files, so verification regenerates the fixed image and formal additions
from that snapshot rather than from a later production revision.

Yosys uses `async2sync` before lowering edge-sensitive formal check cells. The
production core in these jobs has synchronous state updates; reset and enable
are tied high. This transformation is not an asynchronous-reset or CDC proof.
The generated `instrumentation.diff` records the appended formal environment.

The experiment claims no serial-loader proof, peer-engine proof, SDF timing,
analog behavior, unbounded transaction theorem or new verification algorithm.

## Recorded result, 30 October 2026

All 21 positive jobs and 62 covers passed. The three firmware controls failed as
expected, and the verifier confirmed the intended incorrect branch or missing
increment in each counterexample. The solver jobs reported no warnings or
timeouts and took 312 seconds in aggregate on the local machine.

The directed RTL witness recorded 84,201 core clocks and seven transactions.
Complete reads decoded `01941400`, `01951401`, and `ff5c1400`; the 33-edge request
kept the same frame for its valid retry. The final frame held, and START after
watchdog expiry returned to frame zero. The output-release intervals were 75 to
125 ns between the first sampled CS-high row and the first released-output row.
These are sample-to-sample intervals in a zero-delay core simulation, not pad
timing measurements.

Earlier preparation failures are preserved: attempt 01 used symbolic initial
assignments that Yosys rejected; attempt 02 needed edge-sensitive formal checks
lowered before SAT. Attempt 03 passed after those harness corrections. An initial
offline verifier rejected Yosys's WaveJSON because generated signal names contain
unescaped backslashes. The final verifier reads the unchanged VCD instead. These
were tool-integration failures, not altered firmware or suppressed properties.

The evidence snapshot records source commit
`19857b1c8c943d666b6824c01cb11e97a49be718`. The core SHA-256 is
`99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5`;
the little-endian firmware-word SHA-256 is
`eef33615fb4e82ea2f4d4b8405b3fcca12ab5974ecf592924f8eae383819fdf1`.

The saved evidence package is `results/reply_sequence_formal_20261030.tar.gz`.
Its receipt is `results/reply_sequence_formal_20261030.json`. To restore and check
all saved evidence without installing Yosys or Icarus:

```sh
python3 -B experiments/reply_sequence_formal/archive.py restore \
  --archive results/reply_sequence_formal_20261030.tar.gz \
  --sha256 "$(python3 -c 'import json; print(json.load(open("results/reply_sequence_formal_20261030.json"))["evidence_archive"]["sha256"])')" \
  --output build/reply-sequence-formal-restored
```

This verifies the archive hash, every recorded file, and the accepted result using
the verifier saved inside the package. It also preserves the two earlier solver
preparation failures and the first offline-parser failure for inspection.
