# Recovering computed SPI replies on the routed circuit

This page records the October 30 study on the **6×4 routed netlist**. The
[November 24 recordings](https://github.com/stephenebert/buscraft-submission/blob/buscraft-review-8x4-2026-11-22-standard/docs/current-release.md#verify-the-november-24-protocol-and-gpio-checks)
verify the checksum replies on the November 8×4. The November 4 hosted receipt
identifies the [private 6×4 engineering report](https://github.com/stephenebert/buscraft/blob/0f9fda917b2fe96e9977f97894991758e7e45c3a/docs/checksum-routed-replay.md).
The [hardware contract](../../current-hardware.md) gives the submitted circuit’s clock settings.

The combined checksum/recovery firmware passes the declared 40 MHz comparison
between the 6×4 candidate RTL and its routed netlist. One engine computes
replies from incoming SPI data and recovers from interrupted transfers while the
other engine transmits UART. The circuit and firmware are unchanged by this study.

For a controller developer, this is a fixed-length target that can accept a
retry with a different payload and return a reply computed from that new data.
Ordinary deselection needs no firmware reload or host restart. A selected clock
stall deliberately faults the watchdog and needs an explicit selected-engine
restart; UART continues through both paths.

## Results

The [declared plan](../../../experiments/checksum_recovery_routed/plan.json) contains
14 configurations: ten correct programs and four deliberately broken controls.
Each has fresh RTL and gate executions, with busy and isolated-UART captures,
for 56 simulations. Counts below describe the same positive scenarios in each
implementation, not a doubled count of distinct cases.

| Check | Result |
| --- | --- |
| RTL versus routed circuit | All 28 complete capture pairs match in driven public states and timestamps. |
| Computed replies | 438 correct replies per implementation, including retries with changed payloads. |
| Deselection recovery | 366 abort cases per implementation; worst observed release 211.501 ns, within the 800 ns limit. |
| Selected-clock stalls | 15 watchdog cases and 15 explicit restarts per implementation. |
| Concurrent UART | 1,924 complete frames in each implementation's positive busy runs; all 28 busy/isolated comparisons match throughout. |
| Firmware size | Sum: 94/128 words. Both CRC programs: 103/128. Peer UART: 11 words. |
| Software collection | 190 tests pass with no skips or errors; all 140 recorded source files remain unchanged. |

There are 850 positive scenarios per implementation, including startup
and idle checks. Four bad programs are rejected for their intended faults:
missing CS polling, stale accumulator state and missing feedback for each CRC.
The literal `123456789` gives sum `DD`, CRC-8/SMBus `F4` and CRC-8/MAXIM `A1`.

The observer checks actual SPI edges, setup/hold, output enables, clock cadence
and host requests. A separate verifier with no experiment imports independently
decodes the replies using polynomial division, then compares UART and public
pin behavior. Sixteen damaged-capture controls also fail, including changed
reply bits, shifted timestamps and substitution of RTL for the routed circuit.

Review found a gap in the initial receipt checker: it recorded tool hashes but
did not bind every compiler and simulator invocation to them. The tightened
checker rejects an unrecorded executable. The retained integration captures
pass re-audit; the larger study was captured after that correction.

## Scope and reproduction

All three algorithms receive the full bit-interruption suite on engine 0 at
phase 1 ns. Engine 1 uses the representative suite at phase 13 ns. All three
also run the nine-byte literal vector; length 255 is checked for CRC-8/MAXIM.
This bounded gate study does not repeat the earlier 34-configuration RTL matrix,
20 MHz, every one-byte value or the complete engine/phase/length cross product.

The external contract remains 312.5 kHz SPI, 156,250 baud UART, 1.6 us minimum
CS setup/high time and 50 ns reply setup/hold. The captured project clock has a
25 ns period. This comparison ignores only disabled output-latch values and
consecutive unchanged records; it allows no timing shift or tolerance.

The [entry command](../../../experiments/checksum_recovery_routed/README.md) requires
the exact qualified netlist, cell models and physical-audit receipt. These are
external evidence inputs, not files supplied by a fresh clone. The
[result record](../../../results/checksum_recovery_routed_20261030.json) identifies the
captured sources, inputs, observations and independent reviews. Raw captures
remain in ignored local build directories pending evidence packaging.

The netlist is the one qualified by the earlier
[40 MHz timing-margin study](../../hardware-margin-40mhz.md). This adds functional
application evidence, not a new placement/routing or static timing result.
There are no SDF delays, pad/package models, board or silicon measurements. The fixture uses public loader ports but
starts capture after upload; image and launch records bind the firmware.

At the time of this study, the 6×4 candidate still needed normal-build source
and clock settings, a clean release check and matching reviewer documentation
before adoption on `main`.
