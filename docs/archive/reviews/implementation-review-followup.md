# Implementation review follow-up

An independent code review found two important gaps in our earlier checks:
operator interruptions could bypass cleanup, and the selected software tests
omitted the top-level evidence-index checks. The earlier passing counts remain
valid for their selected cases; they were not a complete software regression.

This follow-up starts from `824d7e9d7a2c61e1f3c5502569d31f27e950baef`.
The hardware remains the frozen circuit at
`39baefd6d366a2acd9d109141b951e8599530738`.

## Repairs

| Finding | Change |
| --- | --- |
| Ctrl-C and `SystemExit` bypassed several controller and Linux-host cleanup paths. | Invalidate sessions before recovery, attempt the permitted cleanup, then propagate the interruption. A failed reset callback leaves the clock unchanged. A command interruption releases Pico ownership without globally resetting the peer engine; transport termination retains its documented global-close policy. |
| Current software fixes no longer matched source hashes in several retained experiments. | Bind the original captured sources and the reviewed current helper versions separately. Reject unexpected versions and damaged archives. Do not relabel old executions as runs of the repaired code. |
| The previous selection omitted evidence-index tests; ordinary pytest collection also installed detached-replay guards too early. | Discover tracked software tests automatically and run each module in isolation. Install replay guards when replay starts, while still rejecting forbidden model imports and execution. Skips, missing dependencies and collection failures prevent a passing regression report. |
| The isolated waveform replay copied an incomplete set of current dependencies. | Include the required pin and firmware helpers in the copied tree and its source manifest. Test that tree without access to the timing models. |
| The physical Linux adapter assumed every GPIO v1 timestamp used the monotonic clock. | Require Linux 5.7 or newer before opening devices and record the clock contract. Older kernels use realtime timestamps. Custom kernel changes remain unqualified. |

The GPIO v1 event buffer can overflow without reporting that loss to userspace.
The host documentation now states that observed notifications are not a proof
that every physical edge was captured. See the
[Linux event API](https://docs.kernel.org/userspace-api/gpio/gpio-lineevent-data-read.html).

## Evidence scope

The final software regression passed **1,554 cases across 110 modules**, with
no failures, errors or skips. The report lists 45 simulator or fixture-dependent
modules separately; they are not counted as passing software tests. The index
verified 115 artifacts and 412 retained source files, and the separate OCaml
re-audit checked all 480 retained histories.

Stored results keep their original executable snapshots. The integrity checker
reports both historical and reviewed current helper hashes. Rechecking old traces
does not qualify the current implementation. The repair and reduction adapters
now bind the repaired helpers explicitly and check the required generated firmware
and test-bench identities; a new functional claim still requires a fresh execution.

The full controller workload was rerun against RTL under CPython and Unix
MicroPython with a 128 KiB heap. Both passed all 13 cases, with identical decoded
pin, bus, event and output traces. The MicroPython run ended with 35,584 bytes free
after collection. That snapshot is neither a peak-memory bound nor a measurement
of free RAM on the Tiny Tapeout board.

The [software regression guide](../../release-regression.md) gives the reusable entry
command and explains simulator exclusions. Detailed counts, hashes and retained
pre-fix failures are recorded in the [result record](../../../results/implementation_review_followup_20261017.json).

That immutable record describes capture time: its `committed`, `pushed`,
`review_release_updated` and `live_writeups_updated` flags were all false then.
They are not statements about the current repository. The fixes were subsequently
pushed to `main` at `9ee80c9896192451609aee4ec20e34294c5625ac`; the
follow-up release
records that publication commit and its assets in `RELEASE.json`. The original
record and measured source hashes remain unchanged.

The first broad run also exposed missing dependencies and tests invoked without
their required command-line initialization. Those failures are retained. The
runner now uses the native EEPROM test's actual entry point and lists
archive-dependent CLI checks separately. Fresh firmware and FPGA builds supply
matching inputs for the older board-package checks; old notices were not
substituted for changed sources.

One historical routed-repair capture requires its original observer version.
Its nine controls pass against the verified captured source closure; the same
capture is rejected by the current observer's different source lock. This is
recorded as an archive-context requirement, not a passing current-observer run.

There was no evidence that a speed optimization would improve the demonstrated
workloads. This repair leaves firmware capacity, protocol timing and hardware
unchanged. No new placement/routing, SDF, analog or physical-board
test is claimed. The controller uses a board-shaped facade, not the actual SDK
and USB stack. Existing releases and failed observations remain unchanged.
