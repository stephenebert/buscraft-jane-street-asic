# Full Linux acquisition result

Recorded on 30 October 2026. The pre-execution [plan](PLAN.md) required the full
diagnostic path, explicit acquisition arm and unchanged application acceptance.

| Boot | Original diagnostics | Extra reads | Acquisition | Decoded UART frames |
|---|---:|---:|---|---:|
| extra-0 | 5 | 0 | healthy, fault, recovery | 26 |
| extra-1 | 5 | 1 | healthy, fault, recovery | 29 |
| extra-7 | 5 | 7 | healthy, fault, recovery | 49 |
| Missing arm | 5 | 0 | recovery three times; rejected | 26 |
| No advance | 5 | 0 | healthy three times; rejected | 26 |

The original diagnostics are two real sysfs channel reads and three raw IIO
buffer scans. The first sysfs read returns thermocouple raw value 101. The second
encounters the deliberately faulted frame and returns `EINVAL` (22). Raw scans
then see the held recovery frame. Additional sysfs reads return raw value -41.
Those observations are retained, not skipped to align the application.

An explicit `ARM N 0` request follows the application's buffer-enable barrier.
The public trace records exactly six loader transport requests: the three
nibbles for engine-zero STOP, then the three for START. The matching ACK precedes
the next SPI read. CS stays idle, reset remains released, chip enable stays high
and no engine-one command occurs. The arm consumes 3,975 ns in this fixture;
that number is not measured controller or operating-system latency.

The three application frames are `01941400`, `01951401` and `ff5c1400`.
The application prints 25.25 degrees, an open-circuit fault with temperature
marked invalid, then -10.25 degrees. Public SPI edges reconstruct every bit,
including the diagnostic frames. Clock captures confirm 25,000 ps periods;
SPI half-periods are 3,200 ns. All positive SO releases are within 150 ns.
UART's full decoded stream retains exact alternating 64,050/64,075 ns frame
spacing, including through arm. There are no program reloads or host writes
between acquisition reads.

All five boots use the same guest, application, kernel Image and fixture module
bytes. The no-advance control changes one firmware word from `4401` to `4400`.
The missing-arm control acknowledges the request without issuing the public
commands. Both keep generic SPI timing, UART phase, transfer accounting and
Linux completion intact while failing the required wire and application rows.
The independent verifier confirms the actual initramfs payloads, rather than
trusting filenames or execution receipts alone.

## Retained orchestration failure

`full-linux-01` completed all five boots, but its runner exited 1. All three
positive audits passed. The no-advance control was correctly accepted as an
expected rejection. The missing-arm control had the expected wrong reply
failures plus `arm_idle_bus`, which its allowlist had omitted.

With no arm, its recorded interval has zero duration and ends exactly when the
next acquisition CS asserts. The interval helper still returns the state at
that instant, so the idle-bus check sees selected CS. This is a consequence of
the omitted operation, not a new failure during a performed arm. The corrected
classification requires this exact zero-duration boundary, no public commands,
the wrong wire/application rows, and all generic SPI/UART/completion checks.
Positive acceptance is unchanged.

The original `launch.json`, `linux-result.json`, five `audit.json` files and all
raw captures remain unchanged. `independent-verification-final.json` separately
records the strict review, source hashes and rationale. Three additional
copied-evidence controls are rejected: missing arm evidence, a removed
diagnostic transfer and an acquisition host transition. That review did not
execute the five boots again; the fresh rerun below is separate evidence.

## Corrected command from a clean checkout

On 31 October 2026, the corrected command exited 0 from a fresh detached
checkout at `b206537893759db7f3a6718292134f80ce27a1a4`. All five Linux boots
executed again. Three positive cases produced the expected healthy, fault and
recovery rows. Both faulty cases and all three altered-evidence controls were
rejected as intended. The ordinary independent verifier passed without
`--review-completed-attempt`, including after archive extraction.

All five complete public traces match the earlier run byte for byte. All 2,617
tracked files remained unchanged. A separate raw review checked 120 captured
source files against the commit, verified actual initramfs payloads and decoded
SPI, public arming commands and UART. The
[clean-run receipt](../../results/acquisition_clean_reproduction_20261031.json)
records commands, hashes and checks; the [entry guide](README.md#check-the-clean-rerun-with-python)
gives the saved-result and full-execution commands.

The runtime, kernel and fixture module were verified cached inputs. The guest
and application were compiled fresh. This closes the corrected-command
reproducibility gap on this laptop, not a fresh-machine dependency-build or
physical-integration gap. The original failed packet remains unchanged.

This closes the skipped-diagnostic limitation of the previous Linux sequence
experiment, with an explicit acquisition-ready controller action. It does not
establish physical integration or general automatic acquisition detection.

## Fresh local runtime from a clean checkout

On 31 October 2026 (local time), the new receipt-qualified runtime path passed
from a clean detached checkout at `7a147a0476db9f0298dbd03c41468d29d99100ac`.
The runtime builder performed two no-cache builds from the pinned recipes. Its
Linux image had a different ID from the earlier cached runtime. The runner
checked its receipt, pinned recipe hashes, layer ancestry and installed tools
before executing Linux offline.

With Python 3.12.14, all five boots completed in 7.01 seconds of host wall time,
excluding the runtime build. Three positive cases delivered the expected rows;
both deliberately faulty cases and all three altered-evidence controls were
rejected. The 16 focused runtime tests passed. All 2,624 tracked source files
were unchanged. An earlier pass under the laptop's default Python 3.9 was also
retained; it is a repeat of these same five cases, not additional case coverage.

The original `results/acquisition_fresh_runtime_20261031.json` remains
in the engineering workspace. It records the source and image identities,
independent raw review and archive restoration. This closes the dependency on one preinstalled runtime
image for the documented ARM64 path. The supplied kernel and fixture module
remain hash-checked cached products. The guest, application and RTL simulator
were rebuilt. Production hardware, firmware, original acceptance checks and
historical evidence remain unchanged. The existing Dockerfile warning about
an empty default base-image argument is retained; an explicit qualified parent
was supplied and its ancestry verified.

This is still a synthetic SPI/Linux fixture with paused chip time during IPC.
It adds no SDF, board or silicon measurements and no physical qualification.
