# Experimental 40 MHz: local functional results, 29 October 2026

The explicit `experimental-40mhz-v1` profile passed the controller and MCP23017
Linux checks below. **This is functional evidence only.** The supported default
remains `supported-20mhz-v1`; physical qualification is a separate decision.
The [results record](../results/clock40_adoption_20261029.json) contains exact
source identities and SHA-256 checksums for 74 local receipts and logs.

| Check | Verified result |
| --- | --- |
| 40 MHz CPython controller, experimental core | 14/14 cases |
| 40 MHz reviewed MicroPython Unix, 128 KiB heap | 14/14 cases |
| Default 20 MHz CPython controller, frozen production core | 13/13 cases |
| Matched MCP23017 Linux cases | 9/9 |
| Strict Linux evidence corruption controls | 12/12 rejected |
| Checker and clock unit tests | 15/15 |

The controller summary (`build/controller40-functional-20261029-01/summary.json`, retained local receipt)
and runtime comparison (`build/controller40-functional-20261029-01/runtime-comparison.json`, retained local receipt)
record matching CPython/MicroPython public traces and all 14 case outcomes,
apart from malformed-JSON diagnostic wording. Each 40 MHz packet independently
rejects eight altered clock/evidence controls. Its no-event test observes
24,100.5 us and 964,020 clock edges with hardware still running; the controller
rejects the trial on its 24 ms deadline before the 26.208 ms watchdog.
MicroPython reports **27,072 bytes free after GC**, with 102,464 allocated.
This is neither peak memory nor physical board RAM remaining after SDK loading.
No additional 256 KiB full run was needed after the 128 KiB matrix completed.

The Linux execution report (`build/clock40-linux-20261029-01/run-01/report.json`, retained local receipt)
covers four matched application cases at each clock and one extra 40 MHz case
at 12.5 ns phase: rising-only pulses, active-low both-edge pulses, no-event,
and active-low persistent input. The same experimental core and cached locally
patched `edge_snapshot` driver run at both clocks. Actual kernel GPIO V2 event
records, sequence metadata, logical polarity and live reads are checked against
independently decoded public-wire transactions and bound boot binaries.

The strict re-audit (`build/clock40-coverage-review-20261029-01/strict-reaudit.json`, retained local receipt)
checks actual 25 ns or 50 ns rising-edge cadence across each complete busy and
isolated capture, and derives stimulus phase from recorded SCL edges. Pulse
width remains exactly 1.5 ms, I2C half-period remains 5 us, and UART bit duration
remains 6.4 us. This preserves baud, not identical complete cross-clock streams:
the no-event captures contain 176 UART frames at 20 MHz and 175 at 40 MHz.
Loader duration and inter-frame instruction overhead can differ. Each busy UART
trace instead matches its isolated reference at the same clock.

The exact candidate core SHA-256 is
`ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39`.
Production `src/flex_core.v`, `src/flex_loader.v` and `src/flex_top.v` still match
baseline commit `39baefd6d366a2acd9d109141b951e8599530738` byte for byte.
Worktree HEAD `80d85fa8c4f329a7265f50f7a19af3ab2d3060bf` identifies lineage;
the edited inputs are identified by per-file hashes, not that commit alone.
The result record confirms current controller inputs and Linux execution Python
inputs match their snapshots, except the separately identified newer re-auditor.

Two checker failures remain visible in the
review outcome (`build/clock40-coverage-review-20261029-01/outcome.json`, retained local receipt).
A shortened, internally consistent 101-edge clock observation initially passed
against a much longer trace; the new checker binds both ends to the full raw
capture and rejects it. An existing completion check wrongly demanded a parent
shell exit marker after a guest that powers off directly. It now checks the
actual `LI_COMPLETE` → poweroff sequence. The
false-pass receipt (`build/clock40-coverage-review-20261029-01/pre-fix-false-pass.json`, retained local receipt)
and failed audit receipt (`build/clock40-coverage-review-20261029-01/first-strict-audit-failure.json`, retained local receipt)
are retained. The stricter checker was **not** in the execution freeze. No
simulation, original observer, archived source or raw evidence was rewritten.

These receipts remain in ignored local `build/` directories; this work uploaded
no artifacts and adds no large raw-data archive. Runs used cached immutable
runtime images, a reviewed cached MicroPython binary, and cached kernel/module
dependencies with network disabled. This was not a clean dependency rebuild.
A fresh checkout alone does not contain those dependencies or local receipts.

The evidence does not cover SDF timing, RP2040 execution, USB scheduling, pads,
packages, analog behavior, a physical board or silicon. Guest CPU/IPC waits do
not advance chip time; controller API operations use modeled 250 ns delays.
The pinned SDK can select an 80 MHz RP2040 CPU for 40 MHz project PWM, versus
120 MHz at 20 MHz, so physical monitoring latency remains unmeasured.
Controller MAX31855 SPI vectors passed at 40 MHz in this study. The separate
[assembler and application migration](archive/notes/byte-operations-and-40mhz-applications.md)
later added full MAX31855 Linux checks at both clocks. This record makes no broad
promotion, novelty, competitive superiority or selection-probability claim.
