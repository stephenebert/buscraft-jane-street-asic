# Peripheral assumption checks for ordinary driver code

October 2, 2026. This work responds to Stephen's request for a compelling
developer use case. The practical target is a regression check for a driver
that passes with a simplified peripheral mock but fails with documented device
behavior. A working checker now accepts a complete portable driver through its
documented callbacks and checks its edits through the ASIC's simulated pins.
A separate complete Zephyr application reproduces the authentic scheduling
failure and repair. Both bounded integration gates pass. The ASIC and previous
experiments remain unchanged; comparative usability is still unmeasured.

## The developer task

A developer changes an EEPROM driver. A write followed by a read passes in
their ordinary test, but a device can still be programming when the read is
attempted. Under load, the scheduler can also resume a retrying thread after
its nominal timeout. The historical
[Zephyr repair](https://github.com/zephyrproject-rtos/zephyr/commit/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83)
records this second problem. It is a repaired upstream defect, not our discovery.

The intended user action is: **run my driver edit against a busy peripheral,
show which device assumption changes the result, and retain the failing
scenario while I repair it.** A useful report needs the actual request, reply,
elapsed device time and outcome. A canned explanation or a waveform without
an actionable regression verdict is insufficient.

There is a real model-fidelity gap to start from. In the
[inspected Zephyr emulator](https://github.com/zephyrproject-rtos/zephyr/blob/a9f43dc0f6c6ced6ae53b6219c5c98c522fff542/drivers/eeprom/eeprom_at2x_emul.c),
writes update the backing buffer immediately and zero-length probes succeed;
there is no programming-busy deadline. This source observation does not mean
the current upstream driver is broken, or that all tests need a detailed model.
It also does not mean we ran the 2020 driver inside today's Zephyr emulator.

## Why someone might choose this project

The useful niche is a programmable replacement peripheral with an inspectable
decision before a response or side effect reaches the controller. The same
bounded EEPROM behavior already runs through the ASIC's public pins in RTL.
For MCP23017, the existing demonstration can expose a diagnostic read that
consumes a pending interrupt even when the two proposed reply bytes agree.
The host comparison and the chip's timed continuation have distinct jobs.

The proposed convenience is a ready-to-run peripheral regression that accepts
ordinary driver code and supplies the model, observation and explanation.
The developer should only bind the supported transport/time interface. They
should not have to edit our test fixture each time they change a retry policy.
The existing [candidate tool](at24-candidate-regression.md) is useful but permits
only three helpers inside two pinned source layouts. Removing that limitation
is a concrete adoption improvement over our current product.

An ASIC is not necessary to detect this EEPROM bug. Someone only testing a
Zephyr retry loop on a laptop can reasonably use a timing-aware native emulator.
The eventual pin-level fixture is relevant when the controller is physical or
costly to emulate; physical portability remains unmeasured. Do not turn that
future use into a present hardware result.

## Alternatives considered

| Candidate | Useful part | Decision |
| --- | --- | --- |
| Generic effect watchpoint with a generated field difference | Explains equal-data, different-side-effect cases | A capable callback with the same forecasts and safety engine supplies the same predicate. Do not repeat the old superiority comparison. |
| Refresh an expired response choice without restarting | Could improve the current abort-only interaction | A separate usability feature; it does not supply a stronger application by itself. Defer it. |
| Check complete ordinary driver code against documented peripheral assumptions | Makes an existing authentic case usable during an actual code edit | Select this bounded integration experiment. Require unchanged driver interfaces and keep the timing-aware software baseline. |

## Two independent feasibility gates

These gates have deliberately different evidence boundaries. They are not a
completed full-Zephyr-to-RTL bridge or one universal adapter.

1. **Whole Zephyr driver and real kernel scheduler.** Compile the complete
   historical driver in its source-compatible kernel. Use the public EEPROM
   API and an ordinary timing-aware virtual I2C controller. A higher-priority
   thread creates delayed wake-up through the real kernel scheduler. Do not
   replace `k_sleep` or `k_uptime_get`, extract the retry helpers, or modify the
   driver to reproduce the failure. Compare the authentic old/fixed sources
   under instant, ordinarily busy, delayed-wake and permanently busy conditions.
2. **Independent complete driver through the existing RTL pins.** Compile a
   pinned LibDriver AT24CXX implementation and bind its documented I2C and delay
   callbacks. Reuse the existing EEPROM model, program and public pin observer.
   Respect its requested delays and different transaction history. Test instant,
   ordinarily busy and permanently busy behavior. A deliberate source-copy
   mutation that removes its post-write wait checks whether the same adapter
   detects a regression; it is not an upstream bug discovery.

Each gate fixes its executable contract before running, preserves failed
attempts, records source and binary identities, and rejects unsupported input
or incomplete execution. Expected historical failure is a successful test of
the reproducer, not a passing driver. The second gate must confirm native
returns against independently decoded wire traffic, not model predictions.

The local experimental instructions and results live in
`experiments/at24_full_application/` and `experiments/at24_portable_driver/`.
The initial version of this note recorded the decision before either gate had
a result; the following completion evidence is separate from those plans.

## Complete kernel result

The [full-application review](../../../experiments/at24_full_application/REVIEW.md)
records all eight expected outcomes. Both revisions pass with instant readiness
and ordinary 2-ms programming, and both return bounded errors when programming
never completes. With a higher-priority worker occupying the CPU from 100 to
5,100 microseconds, the old driver returns `-EIO` after its single failed read.
The fixed driver makes a second request at 5,100 microseconds and reads `CA`.

This uses the real kernel's sleep, timer, threads, uptime and driver mutex.
The independent audit checks both complete upstream source trees, the compiled
driver/kernel objects and binaries, and the logged request chronology. It
rejects six deliberately corrupted chronologies. Failed integration/audit
attempts remain recorded. Native POSIX still assigns zero instruction-execution
time except at its timing primitives; this is a deliberate scheduling scenario,
not measured MCU load. This conventional software baseline has no ASIC pins.

## Complete portable driver result

The [portable driver checker](../../../experiments/at24_portable_driver/README.md)
now accepts an entire external LibDriver C file, compiled with its pinned public
header and a separate callback adapter. No function bodies are extracted. The
four supplied files each ran all three conditions through the unchanged ASIC
RTL and 58-word EEPROM program:

| Supplied complete driver | Instant-ready | Programming for 2 ms | Never ready |
| --- | --- | --- | --- |
| Unchanged upstream, 6-ms delay | Pass | Pass | Pass: reports error |
| Intentional edit removing the delay | Pass | **Reject: read fails** | Pass: reports error |
| Separate file restoring the 6-ms delay | Pass | Pass | Pass: reports error |
| Separate 7-ms-delay candidate | Pass | Pass | Pass: reports error |

At the early read in the zero-delay case, both model interpretations are still
active at the held address response. The instant interpretation proposes ACK;
the busy interpretation proposes NACK. The script selects the declared case's
interpretation, then independently decoded pins justify the actual library
return. This records the relevant assumption before it reaches the driver;
selection is scripted, not a measured human debugging interaction. With a valid
delay the normal case has no disagreement, and still passes.

All four files use the same sixteen recorded fixture/adapter inputs. The
library's requested 6-ms and 7-ms delays advance exactly 120,000 and 140,000
RTL clocks respectively. Every execution remains inside the existing watchdog.
The checker performs 773 counted acceptance checks across twelve cases, plus
the reused independent bus/model audits. Four types of corrupted evidence are
rejected for each supplied file. The source, compiler, executable, container
exit and decoded traffic are bound in each saved result.

The initial run is retained as an audit error: controller phase-entry records
were incorrectly treated as actual bit samples. Only the new auditor's event
filter changed before the successful runs. A source-edit precondition also
stopped before making the first candidate: this pinned driver calculates its
delay from `page_delay_ms`, rather than using a literal at the callback site.
The amendment, recorded before candidate execution, changes only the unique
AT24C01 assignment from 6 to 0 or 7; restoring 0 to 6 reproduces the original
file. No scenario or expected outcome changed after a candidate result.

The completion receipt (`results/driver_assumption_workflow.json`, not included) binds both
gates, retained attempts and preservation checks. These new results are not
inserted into the older frozen reviewer archive.

## Product decision

The concrete reason to try this checker is **testing a driver edit against a
peripheral behavior that an instant-ready mock omits, with an inspectable
pin-level result and a regression to rerun**. For the supported LibDriver
interface, supplying a whole source file is now implemented rather than a
proposal. That is an improvement over our three-helper candidate interface.

The intended reviewer task is short: run the complete original driver, remove
the post-write wait in a copy, observe that only the realistic busy case fails,
then restore or change the wait and rerun. This checks the user's code through
the existing fixture. It is not a claim of newly discovering the well-known
need to allow EEPROM programming time.

The two integrations remain separate: the complete Zephyr application uses a
software callback; the complete portable library uses RTL pins. They share the
bounded behavioral question, not one implemented full-OS transport bridge.
Address 0x50, one byte at offset 3, the 2-ms device profile and the current
watchdog remain explicit limits. Neither pass qualifies an entire EEPROM family
or proves a physical controller/chip will work. A capable timing-aware emulator
can produce the same driver verdicts. We have demonstrated more usable input
handling, not faster human diagnosis or superiority to that alternative.

## What would disprove the improvement

For this integration claim, stop if another driver needs function extraction,
a new peripheral model, fixture edits keyed to its name, silent timing changes,
or a verdict based on an expected retry count rather than observed behavior.
Source/API limitations must be visible. A driver that validly waits until the
device is ready should pass even if there is no disagreement to stop at.

Passing these gates establishes broader usability of our implementation. It
does not establish faster debugging. A stronger later adoption test would freeze
the supported adapter contract, give an independent developer a new compatible
driver and the complete specification, and measure first-submission correctness
and required integration repairs. A comparably small conventional emulator
integration or additional errors in our path defeats an ease-of-use advantage
for that task. Do not estimate human time from automated execution time.

## Prior art and claim limits

[Zephyr's bus-emulator framework](https://docs.zephyrproject.org/latest/hardware/emulator/bus_emulators.html)
already runs real drivers and applications over simulated buses, includes an
AT24 example, and supports forwarding bus addresses to another controller.
[Renode's HDL integration](https://renode.readthedocs.io/en/latest/advanced/co-simulating-with-an-hdl-simulator.html)
and its [September 2026 external-control API](https://antmicro.com/blog/2026/09/renode-1-17-0-release)
are stronger general precedents for software, HDL and hardware integration.
Neither whole-driver testing nor carrying tests between environments is our
invention. The earlier [mechanism comparison](../../semantic-breakpoint-distinction.md)
also limits novelty claims for comparison before external effects.

Our precise contribution remains the compact programmable pin engine and its
bounded, time-aware peripheral debugging application. These new gates test
whether developers can reach it through ordinary code interfaces. The previous
comparison ties stay intact; no award prediction follows from these results.
