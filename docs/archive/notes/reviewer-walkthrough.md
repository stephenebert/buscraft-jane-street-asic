# A short Buscraft walkthrough

> This is an earlier design record. For the 50 MHz four-engine submission, see the [reviewer guide](../../reviewer-start.md).

Inspect the recorded HTML report, recovery figure and raw observations.
This guide links the matching evidence; opening it runs no Linux boot,
simulation or physical build. The review package includes no video.

## Open the material

Follow the [reviewer's short path](https://github.com/stephenebert/buscraft-submission/blob/buscraft-review-8x4-2026-11-22-standard/docs/reviewer-start.md#open-the-visual-report-without-docker)
to download, check and extract the frozen engineering release into
`build/routing-inspect-new`. On macOS, from the repository root:

```sh
open build/routing-inspect-new/reviewer/result/index.html
open build/routing-inspect-new/reviewer/result/recipe-engine0/index.html
```

Other systems can open those HTML files in a browser. Keep the extracted
directory intact. The pages display saved observations; opening them does not
run the tests. The eight-chapter report belongs to baseline `39baefd6d366`.

Also open the [recovery sequence](../../figures/recovery-review/recovery-sequence.png)
and [recovery study](stalled-host-linux-review.md). To inspect
its actual Linux console, use the Python-only restoration command in the
[recovery section](https://github.com/stephenebert/buscraft-submission/blob/buscraft-review-8x4-2026-11-22-standard/docs/reviewer-start.md#the-practical-example-recover-when-approvals-stop).
It creates `build/recovery-inspect-new/lost-third/console.log`. This later
supplement comes from clean source `896934c`; it is not inside the baseline ZIP.

## A transaction recovers when its client disappears

Start with the recovery figure and a concrete question: **what happens if the
software approving a held transaction stops answering?** Show the retained
Linux console beside the result:

- The approval client disconnects after two decisions.
- The chip releases the held bus at **16.000050 ms** after its first hold.
- The application receives `EIO`: the initial console result has `return:-1`
  and `errno:5`.
- Explicitly rearming only the target permits the retry: `return:1`, `errno:0`.
- The peer engine's **at least 779 complete UART frames** and full output/enable trace
  match isolated execution.

The target program occupies 50 words; UART occupies 11 on the other engine.
Its watchdog enforces one 16 ms budget across the transaction, without renewing
the deadline for each approval. Power, the clock and the independent bus
controller continue when the approval client disconnects.

The linked sequence figure is conceptual. The recorded release time comes
from public-pin simulation traces. This is a bounded ACK target,
not a complete emulated device. `EIO` is this virtual adapter's error mapping;
another controller may report a different error or time out sooner. See the
[figure notes](../../figures/recovery-review/README.md) for the exact scope.

## Find and repair our own short-read defect

In `recipe-engine0/index.html`, click **Compare original and repaired short-read
traces**. Scrub the **Recorded-time cursor** to show the original program's
unwanted event after an aborted short read, then the repaired behavior.

The original program passes **96 of 120** declared histories; the repair passes
**120 of 120**. Show the case verdict and its **Raw public-pin CSV** link. The
repair uses **64 of 128 words**, leaving half the selected engine's memory free.
The circuit did not change to accommodate this repair. These are our retained
firmware defect and regression cases, not a newly discovered device bug.

## Put the program on the required pins

In the report overview, inspect the explicit engine, pin-map and output
permission declarations. Open `recipe-engine1/index.html` to show the same
qualification mechanism on the other engine and its nondefault physical map.
Both engines have four logical pins routable to any of eight UIO pins, with
exclusive output ownership.

The two recipe chapters execute separately. Use the recovery result above as
the evidence for concurrent UART, rather than implying these chapters ran
simultaneously. The [routing reviewer guide](../reviews/routing-reviewer.md) gives their
exact coverage and bindings.

## The reason to fabricate it

Finish with the [hosted verification](../../hosted-single-job.md#verified-run):
**28 physical metric checks, nine official prechecks and five functional gate
tests passed**. Identify it as a separate run using pinned official tools with
adapted single-job orchestration. The documented hosted-versus-local comparison
connects its circuit to the earlier demonstrations.

Show the [review index](../../submission-index.md) as the next step for a reviewer.
Fabrication would let us measure pad behavior, startup and controller
interoperability. Keep the limits visible: **routed tests are functional without
SDF delays; no board or silicon measurements exist**. These are engineering observations, not a measured
developer productivity result.
