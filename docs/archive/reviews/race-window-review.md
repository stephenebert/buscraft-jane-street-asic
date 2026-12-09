# Interrupt-race boundary sweep

This experiment supplements the accepted `0acae66dcf74b8b52aaa9fe5794f330336b07d25`
release. It does not replace that release or its fresh-dependency qualification.
Production RTL, the instruction set, and the three full upstream Linux drivers
are unchanged. The new material is a bounded timing recipe, instrumentation,
independent observation, and a more complete explanation of the existing race.

## Question and predictions

Can the same persistent GPA0 rise be delivered, consumed without notification,
or followed by a blocked normal GPIO read, depending on its placement and the
driver revision? The [plan](../../../experiments/race_window/plan.json) and
[source notes](../../../experiments/race_window/prediction-notes.md) were written and
hashed before any new DUT execution. The plan SHA-256 is
`62563185b145b25fb38c5f84d976b199916c270d9e1b1424bc53e02e9f94d601`.

The 30-case matrix crosses three unchanged drivers with eight selected delayed
inputs, a before-service control, and a no-input control. The source prediction
is that the old handler loses a new input after the initial flag snapshot and
before its final GPIOA read-clear. An input after that clear should survive for
another service. The first upstream repair returns without releasing a mutex;
the complete follow-up should deliver a later event and release the lock.
These are known upstream defects, not new bug discoveries.

## What actually executes

A real ARM64 Linux kernel, regmap, threaded shared IRQ handling, GPIO event
ioctls and mutexes run in QEMU. The userspace transport connects a virtual I2C
controller to a bounded digital MCP23017 peer and production ASIC RTL. A new
54–60-word program recognizes the common first INTF read, then waits a selected
number of core clocks and raises actual RTL P2. The peer receives that pin as
GPA0; it has no driver-revision selector or expected outcome.

This is a separate timed recipe, not the earlier transaction-counting trigger
whose 61-to-64-word repair is demonstrated on the routed circuit. A fixed delay
from the common prefix matters here: repaired drivers may omit the later reads,
so requiring one of those reads to generate the input would bias the comparison.

Guest computation and socket waiting do not advance chip time. The new fixture
exports a read-only parent-unmask counter. After the first handler completes,
the guest issues exactly 300 existing IRQ-query RPCs, each advancing 100 core
clocks. This supplies a 1.5 ms idle horizon even when the driver skips later
reads. These queries do not occur within the old driver's first handler. The
same schedule and same loaded stimulus program apply to all three drivers.

The independent auditor reconstructs bytes and ACKs from public wires,
identifies the actual P2 edge, reconstructs per-bank interrupt effects, checks
Linux requests against wire replies, and counts actual userspace events. A
normal GPIO-value ioctl tests subsequent mutex progress. Its 10-second block
observation is bounded; it is not a proof of eternal deadlock. Missing stimulus,
wrong placement, incomplete clocks, or inconsistent records are qualification
failures. Qualified disagreements with predictions remain in a separate field.

## Execution record

All 30 boots completed and independently qualified. All outcomes matched the
frozen predictions; the discrepancy list is empty. The same loaded program
hash was observed across the three drivers for every condition. All eight
delayed P2 transitions occurred 0.175 microseconds after the nominal delay,
measured relative to the common first INTFA byte snapshot:

| Actual P2 offset (µs) | Original driver | Race repair only | Both repairs |
| --- | --- | --- | --- |
| 10.175 | Consumed, no event | Pending, read blocked | One event, read completes |
| 90.175 | Consumed, no event | Pending, read blocked | One event, read completes |
| 120.175 | Consumed, no event | Pending, read blocked | One event, read completes |
| 450.175 | Consumed, no event | Pending, read blocked | One event, read completes |
| 575.175 | Consumed, no event | Pending, read blocked | One event, read completes |
| 665.175 | Consumed, no event | Pending, read blocked | One event, read completes |
| 1100.175 | Consumed, no event | Pending, read blocked | One event, read completes |
| 1300.175 | One event, read completes | Pending, read blocked | One event, read completes |

The original driver's first INTCAPA clear occurs at 620.050 µs and GPIOA clear
at 1155.100 µs. Its first GPIO transfer ends at 1280.149998 µs. These are
reference points on that driver's first service, not a shared read schedule:
the repaired zero-flag paths omit the later reads. Before-service inputs at
−329.825 µs are delivered by all three drivers. No-input controls report no
event in all three; only the intermediate repair blocks a subsequent read.

![Measured race-window points](../../figures/race-window/race-window-observed.png)

The accepted matrix is `build/race-window-run-02`; its audit is
`build/race-window-audit-02.json`. The figure's adjacent JSON records that audit's
SHA-256 and every plotted point. The execution freeze SHA-256 is
`dc5bc328055f33c063be2644f974f09abc445f83358fee2eef431696b8084aeb`.
The evidence controls in `build/race-window-controls-02.json` reject all 20
altered inputs and pass six acceptance controls, including retention of a
qualified disagreement with a prediction. These counts include the separately
disclosed console-parser and provenance controls below.

The frozen original auditor rejected three console lines: the kernel appended
the exact startup message `random: fast init done` after a complete JSON reply
in race-fix/10 µs, complete-fix/120 µs and complete-fix/1100 µs. Its failed report
is retained at `build/race-window-original-audit-02.json`. A separate adapter,
written after these observations, splits only that exact suffix onto its own
line, preserving the JSON bytes and raw log. It rejects unknown suffixes,
altered replies and mismatched provenance. The final audit records every
normalized line and its hash. No frozen source, prediction, driver binary,
stimulus or raw observation was changed to obtain qualification.

The first attempt is retained at `build/race-window-run-01`. Three 90 us cases
failed execution qualification after the guest clock horizon stalled or timed
out; remaining work was stopped. The harness had rewritten its full trace after
every small query. Attempt 02 checkpoints every 25 queries and always on arm,
transfer, completion and failure, retaining all observations in memory. It uses
two workers. Predictions, stimulus programs and driver/guest binaries did not
change. This is a harness change, not an improved driver outcome or a claimed
performance result. The original and replacement source freezes are retained.

## Reproduction and limits

See [the reproducer](../../../experiments/race_window/README.md). This sweep reuses the
accepted local runtime, kernel and driver artifacts. The new guest and counter
fixture were rebuilt offline. The reproducer also documents a route to fresh
dependencies; that route must not be confused with what this sweep executed.

`build/race-window-dependency-binding-02.json` links the exact saved inputs to
the earlier completed release's source-to-binary provenance, including all nine
upstream driver source identities. This association was added after execution
and does not rewrite the original freeze. Five separate dependency controls
reject mismatched runtimes, mislabeled source/modules, a detached report and a
saved run with different inputs. The future reproducer performs this dependency
check before execution and records its identity in the new freeze.

The peripheral's whole-byte snapshot at the preceding ACK falling edge is an
explicit model choice. Per-bank clearing at the terminal data-bit falling edge
implements the documented after-LSb read-clear rule with ideal timing. The
datasheet does not guarantee this model's precise input sampling aperture.
Offsets in the figure are functional bus/core time, not a measured physical
race-window width. Selected points do not establish a continuous failure band.

The experiment does not establish manufactured silicon, analog behavior,
arbitrary event schedules, human preference, faster debugging, superiority over
capable alternatives, or an award probability. The practical contribution is a
repeatable source-grounded regression and a causal account of why its outcomes
change at the selected boundaries.
