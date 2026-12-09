# Arm before device configuration, then recognize the target read

This plan precedes measured execution. It tests a practical setup change:
load and arm the pulse generator before the kernel configures its peripheral,
allow the declared background traffic to pass, and produce the selected pulse
while UART continues. Preserve flex-v3 and every previous result; keep the
repository private.

The earlier [pulse-plus-UART comparison](../notes/short-pulse-comparison-review.md)
tied on three recordings that began after configuration. Our current
[pulse generator](../../../experiments/short_pulse_linux/program.py) already imports
START/address recovery and the repaired pointer recognizer. Recovery is not
an entirely missing feature. The new question is whether the complete programs
handle this expanded, explicitly declared traffic while already armed.

## Fixed task and traffic

Both unchanged designs must emit one 1800 us high pulse, starting 10 us after
the first qualifying INTFA read-address ACK falling edge, with the existing
0–2 us recognition allowance. The other engine transmits repeated
`b'IRQ READY\r\n'`, 8-N-1 at 6.4 us per bit. This is a bounded one-shot test,
not indefinite monitoring, repeated re-arming or a parameter sweep. Every
observation must finish before the existing 52.416 ms watchdog interval.

Prepend the eleven actual kernel configuration writes from the qualified clean
case `complete_fix-required-1800us`. Its original `wire/observations.json` has
SHA-256 `91425b0c2060cb7255997b0763966a114bd2e98a78df5f6004e13795dbdb2954`,
bound by [the clean result](../../../results/short_pulse_clean.json) and retained in
both its evidence packet and the later comparison packet. Check this identity
before extracting public SDA/SCL transitions. Independently decode the eleven
writes and preserve their bytes, ACKs and relative timing. They are observed
device configuration traffic, not a recording of every Linux boot operation.

After configuration, append one of the seven established
[background prefixes](../../../experiments/robust_trigger/plan.json):

| Prefix | Required content |
|---|---|
| None | No additional transfer before the target/control suffix. |
| Other address | Completed pointer-write/read to address `0x20 XOR 2`. |
| Other register | Completed pointer-write/read to pointer `0x0e XOR 1`. |
| Address NACK | Target write address NACK, then STOP. |
| Pointer NACK | Target write address ACK, pointer NACK, then STOP. |
| Address-only STOP | Target write address ACK, then legal STOP before a pointer. |
| Repeated START elsewhere | Target pointer write, then a read from the other address. |

Reuse the earlier prefix semantics, including target-looking data bytes in
unrelated reads. These prefixes are generated qualification traffic, not
additional captured kernel activity. Use the recorded nominal 100 kHz bus
cadence (5 us half-period) and the declared source phase zero. Preserve the
configuration segment, prefix and their join at an idle bus separately so
the observer can distinguish their provenance.

Each prefix has a target-present suffix and a no-target suffix: **14 input
histories per chip**. A target is the acknowledged `0x40, 0x0e`, repeated
START, acknowledged `0x41` sequence, followed by a complete read and STOP.
No-target cases receive an idle suffix instead. Supply enough subsequent
clocks to observe the entire 1800 us pulse and continued UART; freeze the
same duration for each matched pair before execution.

For every history and chip, run an additional isolated reference with the
same programs, loading and arming schedule, but idle external bus inputs.
The complete wire gate therefore contains 28 busy/background executions and
28 corresponding idle references. Configuration-only histories remain genuine
no-target tests even though their bus is active.

## Fair implementations and acceptance

Flex-v3 remains baseline `39baefd6d366a2acd9d109141b951e8599530738` at 20 MHz.
Tempo remains revision `65e0a742c1f91ac730c137afea5e154287267d67` at the
previous 50 MHz simulation setting. Its exact RTL, assembler and license are
identified by the [source lock](../../../experiments/robust_trigger/source-lock.json).
Native dividers and firmware optimization are allowed and must be recorded.
These clock settings do not add physical timing qualification.

Both designs may use both engines and all native instructions, counters,
events, FIFO/PULL facilities and ordinary compiler optimizations. Do not force
Tempo to keep an earlier firmware allocation or deliberately duplicate code
to consume its storage. Both receive the same signal mapping, traffic,
requested timing, preparation opportunities and observer. Public host loading
and any FIFO preload finish before the test is armed; no loader commands or
host timing decisions are allowed during either arm's declared autonomous
interval. Kernel/controller I2C activity remains part of the test.

Primary acceptance is the complete public-wire contract:

- No pulse during configuration, background traffic or any no-target case.
- Exactly one correctly timed, correctly sized pulse for each present target.
- No enabled output except the assigned event and UART pins; no reset,
  disabling, reload or manual rearm after the recorded arm request.
- UART enables within 2 us of arming, starts its first frame within one bit
  period of enabling, and remains enabled. All complete frames match the
  repeated payload with 6.4 us start/data bits and at least one stop bit.
  At most one extra bit period of inter-frame idle is allowed. Account for
  partial final frames; require at least one complete eleven-byte payload.
- Each concurrent UART output/enable trace matches its own isolated reference
  over the entire observation interval, aligned once at the final public
  arm request. No local realignment or removed intervals are permitted.

Use the arm-neutral public-pin observer, extended for the declared source
segments. Reconstruct the actual ACK anchor and pulse from raw pins. Bind the
complete external input stream, raw CSV, normalized observations and exact
program images to the frozen declaration. Verify configuration and prefix
identity independently; a failed experiment must not become a passed
application requirement. Run copied-trace rejection controls separately from
DUT measurements.

## Engineering gate and measurement freeze

First implement and qualify the apparatus and both candidates. Firmware
repairs and optimization are allowed before the final measured freeze;
retain the original programs, failures, corrections and engineering results.
A failed first port, oversized unoptimized program or harness problem is not
evidence of hardware incapability.

Before measurement, freeze this plan, case inventory, exact segment joins,
durations, clock epochs, settling convention, sources, programs, runtime and
observer. Run the complete declared matrix. Material corrections afterward
need a separate version with the original results retained. Do not narrow the
traffic contract or substitute secondary metrics to obtain a favorable result.

Report false triggers, missed targets, pulse qualification, UART continuity,
public faults and every failed or incomplete execution. Instruction counts,
free words and latency are secondary descriptions of the tested programs,
not minimum resource proofs. If both qualified implementations meet the
contract, retain a capability tie and stop this gate. A baseline failure can
support a limitation only with a concrete source-grounded explanation after
ordinary engineering correction; it cannot automatically support superiority.

## Separate complete-Linux confirmation

If the fixture implementation is feasible, additionally boot the complete
historical repaired driver and real kernel/application on each arm, with its
trigger and UART already armed before the peripheral's configuration I/O.
Use the existing digital peripheral model and shared controller schedule.
Run one 10 us / 1800 us pulse case and one explicit no-event control per chip:
four fresh Linux boots, each with its own isolated UART reference. The
predeclared application counts are one notification for the pulse and zero
for the no-event control. Check ordinary GPIO completion and final cleared
IRQ as well as the actual configuration, pulse and UART wires.

This confirms normal startup separately from the 14-history wire gate; it
does not claim all seven generated prefixes occurred inside Linux. Preserve
qualified notification discrepancies separately from apparatus failures.
If a port cannot be completed, report it as incomplete rather than inferring
Linux behavior from replay. A wire-level tie remains a tie regardless.

The fixture advances model time during explicit I/O and declared idle clocks;
Linux CPU and IPC waiting do not advance chip time. Neither stage establishes
wall-clock boot duration, physical pulse-width limits, SDF timing, silicon
operation, developer preference, universal uniqueness or selection odds.
Store new evidence separately and check the flex-v3 RTL/release archive and
all earlier plans, programs and evidence remain unchanged.

## Linux apparatus correction before the final run

The first Linux attempt was interrupted while startup was progressing slowly.
The second reached the application's `IRQ observation never settled` error:
its existing 120,000 ms wall-clock guard expired before the fixed simulation
window completed. Neither attempt supplies a completed application result or
evidence of a chip limitation. Retain both attempts and their frozen inputs.

For the replacement four-boot run, build the same guest for both chips from a
separate copy with only that infrastructure guard extended to 3,600,000 ms.
Keep the driver, kernel, fixture, pulse parameters, common controller cadence,
1,000 queries and expected notification counts unchanged. Retain the exact
source difference, compiler invocation and binary hash. This does not extend
the 5 ms of query-driven model time or create a new physical timing claim.
The earlier wire qualification and its declaration remain unchanged.

## Retained first comparison and revised candidate

The first full wire matrix is retained as `preinit-pulse-measured-01`.
Flex-v3 passed all 14 histories; our 61-word Tempo port passed 13 and
mistook the last configuration STOP for START in the remaining history.
It then fired at a later read. This is a port defect, not evidence that
Tempo hardware cannot perform the task. Preserve its program and raw traces.

The revised Tempo candidate adds three native instructions to confirm SDA
is still high after SCL becomes high, before waiting for START. Its pulse
program occupies 64 words; its 53-word UART is unchanged. Re-run the same
complete 14-history matrix, with the first-target requirement unchanged.
Do not substitute a later read or omit the failing history.

Linux attempt 03 completed both flex-v3 cases but sampled Tempo's outputs
before its synchronous reset received a clock edge. Retain it as a partial
fixture failure. Before the next four-boot run, clock reset for one native
period on both implementations before observing outputs. This changes only
reset preparation; the common controller cadence, program loading, pulse,
query window and expected application outcomes remain as declared above.
