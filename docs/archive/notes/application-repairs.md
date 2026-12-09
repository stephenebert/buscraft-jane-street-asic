# From a failed requirement to a tested software repair

Buscraft exposed missing GPIO notifications and misleading temperature
displays. We kept the original inputs and requirements, changed the software
responsible, and ran the examples again. None of these repairs changes the
frozen chip or its instruction programs.

| Requirement | Original software | Separate repair |
| --- | --- | --- |
| One rising notification from the 1,500 microsecond pulse | No notification | One rising notification from the same pulse |
| Both observed directions from the 1,800 microsecond pulse | Falling only | Rising then falling through an experimental kernel/driver handoff |
| Correct MAX31855 temperature conversion | Seven profiles select the wrong ambient scale | All 24 display rows match the original predictions |
| Recognize MAX31855 sensor faults in buffered readings | Nine fault rows print numbers without a label | Nine labelled fault rows with raw frames and withheld temperatures |

These are local repairs to pinned historical Linux code. They are not upstream
releases or claims of new defects in current Linux. The original sources,
failed observations and expectations remain available alongside the repairs.
Their additional [attribution notes](../../../experiments/APPLICATION-NOTICE.txt)
are separate from the unchanged notice input of the retained board builds.

The subsequent [application path audit](application-path-coverage.md) tests
additional API, polarity, changing-data, cleanup and retry paths. It keeps
the repairs below unchanged and checks more of what the application actually
receives.

## Recover the captured edge

The MCP23017 captures a high input when the pulse arrives. By the time the
driver reads GPIO, the input is low again. The historical rising-edge predicate
requires that later value to be high, so the application receives nothing.

The repair accepts the captured direction for a single-edge subscriber when
that pin owns the interrupt and is configured for input-change detection.
It preserves the existing live-GPIO test and dispatches at most once per pin
per service. The 1,500 microsecond rising requirement then passes without
stretching the pulse. The 1,800 microsecond, no-event, persistent-input and
late-input controls keep their previous outcomes.

The [pulse report](short-pulse-repair.md) contains the paired Linux results,
compiled-handler checks, concurrent UART observations and reproduction command.
It also reports both-edge subscriptions separately. A captured port value is
not an edge queue: repeated pulses, destructive reads and the kernel's later
GPIO read can still lose or combine information. The repair makes no claim
that every edge is delivered or timestamped at arrival.

One predeclared control failed with both drivers: the 1,800 microsecond
both-edge case was expected to deliver rising then falling, but delivered
only a falling record. That discrepancy remains a failed requirement in the
report. The full plan does not receive a blanket passing verdict.

## Preserve the event through Linux

The [both-edge follow-up](both-edge-repair.md) fixes a second problem. To label
a both-edge notification, the pinned GPIO event code reads the input again.
That later read can observe the opposite level and clear another pending
event. The driver now passes an explicit event-level snapshot to the GPIO
event code during synchronous dispatch. Ordinary GPIO value reads stay live.

In the paired 1,500 and 1,800 microsecond cases, the baseline reports falling
only; the candidate reports rising then falling. The 1,800 microsecond
requirement is unchanged. Requiring both directions at 1,500 microseconds is
a new, separately declared requirement; the old experiment's one-event
expectation and result remain intact.

All 24 paired Linux runs qualified. The candidate met all 12 requirements,
including both-edge cases through GPIO APIs V1 and V2 and an active-low V1
case. The baseline failed five of the newly tested requirements. All 4,969
complete UART frames matched their own isolated references. Another 2,063
compiled controls exercise snapshot ordering, errors, stale interrupts and
event metadata lifetime. These controls are separate from the Linux boots.

This requires a patched historical kernel and driver, not just a replacement
application or a loadable module for an unmodified kernel. The standard
application ABI is unchanged. The driver preserves the per-pin transitions
represented by cached, owned-capture and current values. It cannot recover
extra pulses missing from those observations, undo independent destructive
reads, or assign original hardware edge timestamps.

## Select the scale by meaning, not directory order

The IIO helper previously accepted the first matching scale filename. When
both generic and channel-specific attributes existed, the directory order
could decide the answer. The ambient channel needs 62.5 m°C per raw unit;
choosing 250 instead turned a 20 °C reading into 80 °C.

The repair opens the exact channel attribute first and falls back only when
it is absent. Malformed or unreadable values remain errors. Eight Linux boots
now match all original display predictions; all raw scans, direct-read results
and SPI replies match the retained before run. Forty-eight compiled-helper
controls exercise directory order, fallback, malformed inputs and I/O errors.
The [MAX31855 report](../../max31855-repair.md) contains the patch and evidence.

Scale selection and fault handling are different requirements. The generic
display still prints nine fault-bearing rows without an indicator. Their raw
fault bits remain available, and an application must interpret them before
treating those numbers as valid temperatures.

The separate [sensor-aware display](../../max31855-fault-display.md) now does that.
It prints `OPEN_CIRCUIT`, `SHORT_TO_GND` or `SHORT_TO_VCC`, keeps the raw frame,
and withholds misleading temperatures. Eight Linux boots produced 15 valid
numeric rows and nine correctly labelled fault rows. All raw scans, direct
read results and wire replies match the scale-only run. Another 65 compiled
controls cover combined faults, malformed frames, metadata and read errors.
This opt-in utility requires the validated MAX31855 buffer layout; it does
not change the original generic example.

## What this adds

The first repair's clean-checkout regression passed **1,687 tests in 129 modules**,
with no failures, errors, skips or source changes during execution. It used
the documented fixture archives and an existing qualified Python environment.
The [handoff receipt](../../../results/application_repairs_20261028.json) binds that
result to tested code `0787ba6e888e1b4b8f47402f64c72a4e0f44ebec`, the two
experiment records and their retained limitations. It includes a compressed
copy of the complete software report. This software aggregate does not count
the separate Linux boots or claim that the full pulse plan passed.

The later follow-up receipt (`results/application_followup_20261027.json`, not included)
records **1,718 passing tests in 134 modules** from a clean checkout of
`6fd970214f1a8dfca882afcc27764216c592a64a`, with no failures, errors, skips or
source changes. It reused the documented fixtures and qualified Python
environment; 46 simulator or fixture-specific modules remain separate.
The documented both-edge packet verification also passed from that checkout.

The first attempt exposed a packaging mismatch: added attribution changed the
root notice hash bound to old board builds. We preserved every attribution
line in a linked supplement and restored the original notice input. No
checker, build receipt or executable code was changed. The failed run and
successful repeat are both retained in the follow-up receipt.

The useful workflow is concrete: specify an application requirement, confirm
the input at the pins, reproduce the failure, then test a software repair with
the same stimulus and controls. These examples demonstrate that workflow, not
a measured productivity advantage over other tools.

All execution was local, using previously qualified runtime/kernel inputs.
The frozen hardware remains `39baefd6d366a2acd9d109141b951e8599530738`.
These are functional Linux/RTL simulations without SDF delays or board and
silicon measurements. The pulse widths describe the modeled schedule rather
than physical minimum input widths. The refreshed write-up receipt (`results/overleaf_application_followup_20261027.json`, not included)
binds the PDF and editable source that now include these results. Older exports
and their receipts remain historical records.
