# Computed SPI replies that recover after interruption

One firmware image now receives a payload, computes its sum or CRC, and
recovers from an interrupted request or reply. It combines the candidate's
byte operations with the existing CS-polling recovery technique. The hardware
and its 128-word instruction stores are unchanged.

This closes a limitation of the earlier checksum example: an incomplete
transaction no longer leaves the target waiting for the rest of that frame.
Raising chip select releases MISO; the next selection resets the accumulator
and accepts a fresh payload. The controller need not reload or restart the
program between these transactions. A stopped clock with CS still asserted
instead trips the watchdog and requires an explicit restart of that engine.
The other engine keeps running UART in both cases.

## What passed

The full local run contains 30 positive configurations and four deliberately
broken programs, each with a separate isolated-UART reference: 68 simulations.
The main four-byte matrix exercises both engines at 20 and 40 MHz, including
two input phases at 40 MHz. Additional cases cover every one-byte value and
payload lengths 9, 16 and 255.

| Check | Observed result |
| --- | --- |
| Complete replies | All 2,994 match an independent sum/CRC calculation, including retries with changed payloads. |
| Ordinary deselection | 1,998 abort cases recover without host service. The longest observed MISO release is 424.001 ns, within the declared 800 ns limit. |
| Stalled selected transactions | All 72 watchdog cases release MISO and latch a fault; 72 selected-engine restarts permit fresh transactions. |
| Concurrent UART | 9,492 complete frames across the positive busy runs. Every complete output/enable trace matches its isolated reference. |
| Firmware size | Sum: 94/128 words. CRC-8/SMBus and CRC-8/MAXIM: 103/128 words each. The peer UART uses its existing 11-word program. |
| Software regressions | 179 tests pass without skips or errors, including all 765 algorithm/length assemblies and mutation-sensitive polling bounds. |

The 5,184 positive scenarios include startup, idle and restart checks, so they
are not 5,184 complete data transactions. The four bad programs separately
demonstrate rejection of missing CS checks, stale accumulator state and missing
CRC feedback. Their failing observations are retained as expected failures.

The literal `123456789` produces sum `DD`, CRC-8/SMBus `F4` and CRC-8/MAXIM `A1`.
The observer checks actual SPI edges, payloads, reply setup/hold, output enables,
clock cadence and host requests. It rejects missing or weakened scenario lists.
Actual host-request capture verifies that ordinary recovery does not quietly
restart the target or touch the UART engine.

A second observer, using polynomial division and no experiment imports,
independently decodes all 2,994 positive replies and matches all 34 UART pairs.
Fifteen damaged-observation probes are rejected, including a wrong reply bit,
a truncated clock capture, omitted cases and an interrupted UART output enable.

## Use and repeat

The [experiment guide](../../../experiments/checksum_recovery/README.md) gives one
local entry command, and the [prospective plan](../../../experiments/checksum_recovery/plan.json)
defines the acceptance conditions. The runner takes a fresh source snapshot
and records tool identities, program images, launch commands and raw pin/clock
captures. The [result record](../../../results/checksum_recovery_20261030.json) binds
the observed results to those inputs. Raw captures remain in ignored local
build directories, not a published release asset.

This is a useful fixed-length SPI test target for a controller that must retry
an interrupted transfer and obtain a reply computed from the new data. It
computes a checksum reply; it does not validate an incoming checksum field or
implement a named sensor's register map. These are conventional CRC and polling
techniques integrated into Buscraft firmware, not a new CRC algorithm.

Both clock rates use the same external contract: 312.5 kHz SPI, 156,250 baud
UART, at least 1.6 us CS setup/high time and 50 ns MISO setup/hold. The main
watchdog is 819.2 us; boundary-length runs use the default 13.1072 ms budget.
The fixture uses public loader ports, but capture begins after program upload.
Image and launch hashes bind the uploaded firmware; there is no saved full
upload-bus transcript or instruction-memory readback.

This original run is functional candidate RTL evidence at selected timings.
A later [routed-circuit comparison](checksum-routed-replay.md) repeats a bounded
40 MHz subset with fresh RTL and gate captures. Neither study adds SDF delays,
a Linux driver, board or silicon measurements, or establishes maximum speed or
every asynchronous arrival phase. The frozen release, production RTL and main
branch remain unchanged.
