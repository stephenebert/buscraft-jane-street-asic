# Check the application outcome, not just the bus reply

The GPIO repair showed why a correct register value is not enough: another
layer can lose or mislabel the event before the application sees it. We
reviewed the other examples for the same gap and added tests at four handoffs.
The frozen hardware and existing application repairs are unchanged.

| Path | What the earlier tests did not establish | New check |
| --- | --- | --- |
| [GPIO events](application-gpio-paths.md) | Several API and active-low modes had compiled controls but no complete Linux boot. V2 record metadata was not checked. | Real V1/V2 subscriptions, logical event direction and order, V2 offset and sequence fields, and ordinary live reads, with concurrent UART. |
| [Sensor display](../../application-sensor-paths.md) | Each Linux boot repeated one frame. Read-error controls called a helper rather than the full application cleanup path. | One process reads healthy, faulted and recovered frames. Retryable and fatal reads exercise the actual utility and kernel buffer cleanup. |
| [I2C recovery](application-recovery-paths.md) | Approval loss was tested only at the last ACK. Retry data was identical to the original request. | Disconnect before each ACK, report the error through Linux, rearm and retry different bytes on the same descriptor. |
| [JTAG host workflow](../../../experiments/application_jtag_paths/README.md) | The synthetic target always began in reset. The checker collected results by tag, hiding duplicates or reordering. | Start in all 16 TAP states on either engine, reset, read IDCODE and BYPASS, and require exactly ordered host results while UART runs. |

## What counts as a result

The Linux tests connect real kernel and application code to digital peripherals
and the unchanged RTL. Their observers check the actual pin trace and the
application output. A successful transport call alone is insufficient.

The GPIO suite qualifies 24 paired Linux boots. The repaired handoff meets
all 12 requirements; the capture-only baseline meets 10. All 20 V2 boots
have the expected line identity and sequence metadata. The 4,767 complete
UART frames match their isolated references. Copied records with wrong
directions, reversed event order or incorrect live values are rejected.

The sensor suite executes seven cases and 58 SPI transfers. A single process
correctly labels faults and returns to numeric readings on healthy frames.
EAGAIN and EINTR retain the requested samples. Zero, partial and EIO reads
produce diagnostics without stale temperatures and leave the real kernel
buffer disabled. The scale-only control sees the same wire trace but fails
the fault-aware display requirement.

The I2C suite tests healthy operation and loss at all three ACK boundaries.
An intentionally stale retry succeeds at the ioctl layer but fails the new
freshness requirement. This distinguishes a useful application test from a
check that merely asks whether two calls returned success.

JTAG passes 32 startup sessions and repeats them from saved source with
identical pin and host observations. Two four-clock reset controls must
return the wrong IDCODE, not merely fail a clock-count assertion. Altered
host records confirm that duplicated results, reordered results and wrong
IDCODE bytes are rejected. This is an improvement to the evidence checker;
it did not require a chip or firmware change.

Each report distinguishes expected baseline failures from execution or audit
failures. Plans, source snapshots, commands, raw observations and unsuccessful
preparation attempts are retained. The new commands are in the linked guides.
Their archive verifiers inspect saved observations; they do not rerun Linux
or RTL. The software regression discovers the new tracked test modules.

## Boundaries still worth stating

These tests cover selected paths, not every possible application:

- GPIO uses one input line. Multi-line ordering, subscription close/reopen,
  reconfiguration, debounce and queue overflow are not established here.
  The driver cannot reconstruct edges absent from the peripheral's observations.
- Sensor frames change through explicit host reloads between transfers.
  Read-result injection happens in user space. There is no analog thermocouple
  model or claim of autonomous changing-value firmware.
- I2C recovery uses a generic ACK target and a virtual controller. It does
  not establish stateful device recovery or a particular physical Linux adapter.
- JTAG uses one synthetic TAP, not a commercial device, Linux JTAG stack or
  multi-device scan chain.
- SPI framing/recovery and UART timing retain their existing digital tests.
  UART here is a concurrent pin-level workload, not a USB-to-TTY application.
  Historical Zephyr EEPROM studies remain software feasibility evidence, not
  end-to-end tests of the current chip.
- These additions use existing qualified simulator/kernel dependencies.
  They do not repeat physical design, add SDF delays, or establish board RAM,
  electrical margins or manufactured-silicon behavior.

E34 in the updated write-up summarizes these results. The
PDF/source receipt (`results/overleaf_application_paths_20261028.json`, not included) and
Google Doc receipt (`results/google_doc_application_paths_20261028.json`, not included)
record their separate document revisions. In the private review draft, start
with `START-HERE-PATHS-20261028.md` and verify `APPLICATION-PATHS-SHA256SUMS`.
Earlier executions, document exports and release evidence are preserved.

## Reproduction result

A clean checkout of `98fdeb50ddba5647a70638aa2848c3ed6201896d` passed
**1,756 software tests in 138 modules**, including 38 new focused checks.
There were no failures, errors, skips or source changes during the run.
The 46 simulator or fixture-specific modules remain separate from that count.
The four new observation packets and the existing evidence index also passed
from the same checkout. The Python environment and documented fixture archives
were reused, not rebuilt.

The handoff receipt (`results/application_path_coverage_20261027.json`, not included) records
commands, source identities, archive hashes, the complete compressed regression
report and the distinction between fresh execution and replay. The separate
experiments above executed 36 Linux boots, plus 32 positive JTAG sessions and
two short-reset controls, repeated from saved source. Those executions are
not counted as software unit tests.

The later [boot-payload review](boot-payload-review.md) repairs a checker gap,
not a demonstrated application or hardware failure. Its strict audit checks
all 36 retained images, including 223 regular payloads and 432 symlink targets.
A separate [controller probe](../../../experiments/controller_lifecycle/README.md)
passes 648 injected callback failures and nine completed rejection/retry cases
against a CPython stub. The [final clean review](../../../results/application_path_final_review_20261028.json)
at `113665f` passes 1,794 software tests in 140 modules with no failures, errors
or skips; 46 simulator or fixture modules remain separate. Qualified dependencies
were reused, and observation replay is distinct from a new Linux execution.

## Follow-up: failures outside the normal application path

Three further software defects are repaired at `6016588`: an ARM failure after
START could leave a reusable controller session, malformed numeric sensor
options could reach device lookup, and Python optimization could remove recovery
experiment checks. The controller now invalidates the failed session and releases
Pico drive; this does not stop the ASIC engine or its peer. The sensor utility
checks complete numeric tokens before device access. Recovery preflight now uses
explicit checks before starting external tools.

The [repair receipt](../../../results/software_edge_case_repair_20261028.json) records
**1,810 passing software tests in 143 modules** from a clean checkout, with no
failures, errors or skips. Sixteen new test methods include 120 complete sensor
CLI invocations and 100 runner controls across normal and optimized Python.
The 46 simulator or fixture modules remain outside that software count.

A fresh 13-case controller workload also matched between 128 KiB Unix MicroPython
and CPython on the unchanged RTL. The rebuilt sensor utility passed 65 compiled
display, read and layout controls. Qualified dependencies were reused. There were
no new Linux boots, SDF runs or board measurements. Earlier evidence and document
exports keep their original identities.
