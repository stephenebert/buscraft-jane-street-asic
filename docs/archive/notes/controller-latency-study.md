# Upload and arming latency

Keep the existing 2 µs wait for now. The shorter wait works in the sampled
simulations and reduces requested waiting, but we have not established how
much of that saving appears on the board or which application needs it.

The experiment ran the deployed controller against the frozen 20 MHz RTL,
using both CPython and Unix MicroPython with a 128 KiB heap. An isolated
subclass requested 1 µs instead of 2 µs for each continuous loader wait.
Validation, ownership checks, route readbacks and ACK polling stayed intact.

## Results

At the nominal **assumed 250 ns per board API call**:

| Operation | Released controller | Experimental shorter wait | Requested-wait saving |
| --- | ---: | ---: | ---: |
| Upload 53 words | 3.392 ms | 2.730 ms | 0.662 ms |
| Upload 64 words | 4.0685 ms | 3.2745 ms | 0.794 ms |
| Upload 128 words | 8.0045 ms | 6.4425 ms | 1.562 ms |
| ARM with program already loaded | 72.75 µs | 58.75 µs | 14 µs |
| Routes, UART peer, 64-word upload and ARM, after startup | 6.11125 ms | 4.90925 ms | 1.202 ms |
| Same setup including cold startup | 36.1765 ms | 34.9745 ms | 1.202 ms |

These are **modeled times, not physical board measurements**. They include
explicit waits and the assumed API costs. They exclude local interpreter
computation and USB transport. Simulator wall time is recorded separately and
is not used to predict board latency.

The absolute reductions in requested waiting are identical across the sampled
API costs: 0.794 ms for the 64-word upload, 14 µs for ARM and 1.202 ms for
setup through ARM. They follow from the same number of waits being shortened
by 1 µs. This assumes the observed first-poll ACK path and exact requested
wait durations; it is not an assumption-free prediction of physical savings.

Startup accounts for 30.06525 ms in the nominal model, including 30 ms of
deliberate millisecond waits. Consequently, the nominal upload improves 19.5%
and setup after startup improves 19.7%, while the complete cold operation
improves 3.3%. The after-startup row is a measured segment of the same cold
trial, not a demonstrated lifecycle for repeated trials without reset.
The source-based predictions for upload and ARM matched the recorded times
exactly.

The sensitivity study paired both wait settings at three API costs and two
initial phases. The phases produced the same elapsed times within each pair.

| Assumed API cost | Released cold operation | Shorter-wait cold operation | Saving |
| --- | ---: | ---: | ---: |
| 50 ns | 33.1745 ms | 31.9725 ms | 3.62% |
| 250 ns | 36.1765 ms | 34.9745 ms | 3.32% |
| 1,000 ns | 47.434 ms | 46.232 ms | 2.53% |

The [plan](../../controller-latency-plan.md), written before execution, required at
least a 10% improvement in the complete operation to justify a default change
without an application deadline. None of the sampled assumptions met it; the
original plan and result are retained. Review exposed a weakness in that rule:
even algebraically removing every continuous-loader wait, with other work
fixed, would save only 5.07–7.25% across this grid. A 10% cold threshold cannot
discriminate among changes limited to these waits. That hypothetical zero-wait
case was not executed and is not a functioning controller proposal.

The cold percentage therefore does not establish that the upload improvement
lacks value. Percentages depend on the assumed API costs and are conditional
model results, not board-performance claims. The decision below rests on the
unmeasured physical benefit and application need. These assumed costs are not
bounds on real board performance.

## What was checked

All **14 simulation runs, covering 30 cases, passed the independent audit**.
The nominal five-case runs used both interpreters and both wait settings; the
remaining ten runs completed the MicroPython sensitivity grid. CPython and
MicroPython produced matching modeled timings and protocol counts.

The public ACK trace confirmed every accepted uploaded word and the route
readbacks. The second engine continuously transmitted UART `BC` while the
target loaded. The audit decoded complete UART frames and checked their bit
interiors. In every armed case, the actual 64-word MCP trigger started cleanly
and raised its output after the selected input edge, before the next input
transition. The fixture supplied an I2C vector; it did not rerun Linux.

The 1-, 16- and 128-word cases are upload-only probes. The 53-word case uploads
the real MAX31855 program but does not execute its SPI application here.
Acknowledged transfers are not instruction-memory readback.

Three deliberately damaged evidence copies were rejected: a changed upload
command, an inconsistent wait duration and a shifted UART edge. The untouched
evidence passed before and after those controls. The auditor also rejects
Python's assertion-disabled mode.

The initial audit failed on an observation-window mistake: it admitted a UART
frame with only 9.5 bit periods remaining, then checked all 10 bits. The
corrected audit admits only complete frames and retains the full bit checks.
The failed audits remain alongside the original observations; simulation
traces were not changed to obtain a pass.

## Decision and limits

The candidate is useful to retain for a workload that reloads programs
frequently or has a measured arming deadline. It is not enabled in the deployed
controller. Reducing requested waits trades away timing allowance without
yet demonstrating an actual board speedup. Interpreter overhead and sleep
granularity are unmeasured; no present application deadline requires the change.

Three other possibilities deserve different treatment:

- **Ownership checks:** 7,539 of the 9,922 modeled API calls in a 64-word upload
  read clock frequency, reset or Pico drive ownership. Their count is verified;
  their real cost is not. Checking less often would delay detection of ownership
  loss. Any experiment needs an explicit detection bound and interruption and
  mid-upload fault controls. The current checks stay intact.
- **Startup:** 26 ms comes from the high and low intervals of 13 manual clock
  cycles; another 4 ms comes from standalone settle waits. This is not simply
  repeated pin configuration that can be batched away. Faster startup needs
  separate reset and board-timing qualification.
- **Peer reuse:** the current controller allows one ARM per instance, and
  FINISH/close resets and stops the shared hardware. Hoisting UART setup across
  trials would require a different lifecycle and isolation checks. It is not a
  free harness change under the present contract.

An added source guard checks that the experimental `_advance` differs from the
reviewed deployed method only in its wait floor. It rejects other changes to
that method or the candidate's top-level class inventory before launching a
new experiment. It does not validate arbitrary behavior elsewhere in the
module. Even a legitimate future `_advance` refactor requires reviewing the
comparison again, rather than simply updating the pinned method. The original
captured runs remain unchanged.

This study uses functional RTL without SDF and a board-shaped API facade,
not the RP2 firmware or Tiny Tapeout SDK implementation. Two initial phases
do not establish electrical timing margin. The runs use healthy first-poll
ACKs; extra polls would add waits and reads, not new request frames, and their
cost was not profiled. Candidate failure-path testing and
physical qualification would still be required before adoption. No board or
silicon latency was measured.

Production source at `c17a6a1835e8dab18cc919ff65a5174225690d13` and the frozen
hardware baseline `39baefd6d366a2acd9d109141b951e8599530738` are unchanged.
Both repositories remain private. This study used existing local dependencies;
it did not launch hosted builds or change the $0 spending limit.

## Reproduce and inspect

- [Fixture and commands](../../../experiments/controller_latency/README.md)
- Machine-readable results (`results/controller_latency_20261018.json`, not included)
- [Final review checks](../../../results/controller_latency_closure_20261018.json)
- Local observations: `build/controller-latency-20261018-01/`

The aggregate receipt binds the pre-run plan hash, runtime image, captured
execution sources, current auditor, run evidence hashes and negative controls.
The original per-run manifests predate inclusion of the plan; its unchanged
hash is bound through the top-level `before.json` instead. The repaired auditor
is identified separately from the execution snapshots. The
[original review handoff](https://github.com/stephenebert/buscraft-submission/blob/buscraft-review-8x4-2026-11-22-standard/docs/submission-index.md#earlier-review-handoffs)
includes these observations as a separate latency supplement. Read `LATENCY.md`
and verify `LATENCY-SHA256SUMS` before restoring it. `LATENCY.json` identifies
the later package commit; the original receipts retain their capture-time
source revisions and local-only flags. Earlier release assets remain unchanged.
The original write-up summarizes the modeled result and
the decision to retain the deployed wait. The release's `WRITEUP.*` supplement
retains that first export; `EDITORIAL.*` binds the current PDF and editable
source after shortening Section 5. The latency paragraph is unchanged.
