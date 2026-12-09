# Implementation bug review

This is the earlier captured review. The [follow-up review](implementation-review-followup.md)
covers interruption cleanup, evidence bindings and the broader software regression.

This review starts from `546a68214640c32e80fadaa3e043fdca8147b3d5` and covers
the controller, physical Linux host adapter, firmware generators, timing
helpers and current RTL. It found reproducible software defects. No new
production RTL defect was reproduced within the bounded review.

The audit review update
packages these repairs and their captured evidence as an additive private draft.
Its release manifest identifies the committed source. Earlier releases, captured
source and observations are unchanged. The frozen hardware remains
`39baefd6d366a2acd9d109141b951e8599530738`.

## Findings and repairs

| Finding | Consequence | Repair |
| --- | --- | --- |
| Peer uploads and several other validators collected an entire iterable before checking its capacity. | A programming mistake could exhaust RAM or never reach validation. The missed peer upload path raised `MemoryError` after 8,193 words in a 128 KiB MicroPython run. | Reject oversized sequences before copying; stop image, payload and route iterators at the first excess item. The peer now rejects after 129 words. The timeout HEX reader stops after word 129. |
| The physical Linux adapter counted rising events without checking timestamps. | A notification queued before the trial could be counted as its result. | Require each event timestamp to lie between the kernel trigger and the end of observation. Keep raw events when rejecting the trial. |
| A serial read error bypassed shutdown. Failed shutdown could leave a controller marked usable and skip releasing Pico pins. | Recovery could reuse an invalid session or leave ownership cleanup unfinished. | Invalidate the session and receipts first, attempt cleanup on either transport direction, and report incomplete cleanup. Do not report a successful close or falsely claim no reset occurred. |
| Cleanup could stop the clock even when asserting reset failed. | A live output could remain driven while its watchdog stopped ticking. This also appeared in our first attempted shutdown repair and was caught in independent review. | Leave clock policy unchanged after failed reset assertion; still attempt Pico release. Stop and park the clock only after the reset callback succeeds. |
| Direct UART/SPI timing-analysis calls accepted an empty command domain. | A HALT-only image could receive `passed=True` with zero cases. | Require a nonempty byte domain before analysis. The command-line validator already rejected empty domains; this finding does not invalidate archived CLI results. |

The GPIO check uses the kernel's monotonic timestamps. Events are buffered before
userspace reads them; reading an event during a trial does not mean it occurred
during that trial. Timestamp checks establish a window, not causality. The v1
GPIO buffer also cannot report overflow to userspace. See the
[Linux event API](https://docs.kernel.org/userspace-api/gpio/gpio-lineevent-data-read.html).

## Verification and evidence

The [result record](../../../results/implementation_bug_review_20261017.json) binds
the final software, tests and raw receipts. Local evidence is retained under
`build/bug-audit-20261017-01/`, including pre-fix failures and intermediate
repair attempts. No failed observation was rewritten as a passing one.

The final repair passed 448 software tests, with no failures, errors or skips.
The same 13-case controller workload passed under CPython and Unix MicroPython
at both 128 KiB and 256 KiB. Independent decoding found identical pin, bus,
event and output traces across all three runs, including MAX31855 transfers
with concurrent UART. All 27 captured source files matched across runtimes.
The 128 KiB run ended with 35,840 bytes free after collection; this is a
snapshot, not a peak-memory bound.

Separate checks exercised 12 MicroPython failure controls and 14 startup
cases. The 47 focused controller tests are included in the 448-test result,
not added to it. Earlier passing runs tested an intermediate shutdown repair;
they remain available but are superseded by the final runs below.

A separate RTL test checks all 65,536 instruction words in eight constructed
states: 524,288 transitions. It compares next state and outputs, and detects
three deliberate defects in copied RTL: retaining drive on fault, dropping
the upper JPIN target bit, and replacing RX reversal with a copy. The production
RTL is unchanged. These are single-instruction states, not a proof that every
state is reachable or that all possible states have been checked.
The [core replay guide](../notes/core-transition-replay.md) names the retained packet,
checksums and commands for fresh execution with Icarus.

Thirty-one representative firmware images remain byte-identical after the
tooling repairs. The changes validate inputs and error handling; they add no
hardware capability or protocol speed claim.

### Recheck the final runtime captures

Run from the repository root after restoring the local evidence folder:

```sh
python -m experiments.micropython_controller.audit build/bug-audit-20261017-01/final-micropython-128k
python -m experiments.micropython_controller.audit build/bug-audit-20261017-01/final-micropython-256k
python -m experiments.micropython_controller.audit build/bug-audit-20261017-01/final-cpython
python -m experiments.micropython_controller.compare build/bug-audit-20261017-01/final-micropython-128k build/bug-audit-20261017-01/final-cpython --output build/bug-audit-20261017-01/recheck-128k.json
python -m experiments.micropython_controller.compare build/bug-audit-20261017-01/final-micropython-256k build/bug-audit-20261017-01/final-cpython --output build/bug-audit-20261017-01/recheck-256k.json
```

The result record includes captured execution commands, source hashes and
receipt hashes. Its local-only status describes the original audit capture;
the later release manifest records the packaged commit and assets. A fresh
clone alone does not contain the ignored evidence directory. The review
package supplies the captured observations and an offline audit command.

## What this does not establish

The failure controls use deliberate software exceptions. They do not qualify
a damaged board, failed reset wire, USB disconnect or electrical fault. An
incomplete shutdown remains an error: releasing the Pico's drive does not
prove the ASIC released its outputs. Leaving a running clock alone preserves
an armed watchdog's opportunity to expire; it cannot guarantee that arbitrary
firmware has armed one.

The controller workload executes actual Unix MicroPython against a board-shaped
facade and RTL. It does not execute the real board SDK, USB or physical pins.
Its heap snapshots are not peak bounds or physical-board RAM measurements.
The earlier RP2350 memory study tested earlier software hashes and remains
separate historical evidence.

This review does not establish bug-free software or silicon. No new placement,
routing, SDF, analog, board or manufactured-chip test was run. The
updated software has an additive review package and refreshed write-up snapshots;
earlier releases remain unchanged. Both repositories remain private and Actions
remains disabled; the spending limit is unchanged.
