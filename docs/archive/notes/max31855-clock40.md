# MAX31855 Linux application at 40 MHz

**Current status:** the 40 MHz circuit in this study is now selected by the
normal ASIC build. See the [hardware contract](../../current-hardware.md) and
[current release checks](../../current-release.md). The candidate and unchanged-RTL
wording below describes this study's execution-time source, not the current
build selection. The frozen 20 MHz baseline and these original observations
remain unchanged.

The candidate core passed the complete sensor application at 40 MHz while the
second engine transmitted UART. The same 15 Linux cases also passed on the frozen
20 MHz core. This is an application migration result, not a change to the supported
hardware baseline or a physical speed measurement.

Both runs kept SPI at 156.25 kHz and UART at 156,250 baud. The sensor firmware
still uses 53 words. Its watchdog operand doubles from 64 to 128, preserving an
819.2 microsecond deadline despite the faster project clock. UART's bit period
likewise doubles from 128 to 256 core clocks.

| Observed result | Frozen 20 MHz | Candidate 40 MHz |
| --- | ---: | ---: |
| Complete Linux boots | 15 | 15 |
| SPI transfers / sampled bits | 122 / 3,904 | 122 / 3,904 |
| Correct specialized display rows | 37 | 37 |
| Recorded project-clock rising edges during Linux cases | 726,838 | 1,244,101 |
| Project-clock interval | 50 ns | 25 ns |
| Largest observed chip-select-to-output-release interval | 213 ns | 126 ns |
| Stalled-clock watchdog fault interval | 819,363 ns | 819,301 ns |

The eight constant cases cover positive, negative, hot, cold and zero readings,
plus each individual sensor fault. The seven persistent cases cover a changing
stream, combined faults, a malformed frame, recovery, retryable reads and three
fatal read paths. Each uses the real Linux driver and buffered application.
Checks include direct sysfs reads, raw scans, corrected scale, fault labels,
disabled buffers and detached triggers. The scale-only generic application is
retained as a negative control: it does not satisfy the fault-labelled display
requirement.

Public-pin traces, sampled SPI bits and literal expected display rows agree
across both clocks. UART decoded 561 frames at 20 MHz and 473 at 40 MHz during
the Linux cases, plus 13 during each watchdog probe. These counts cover different
loading and instruction-duration spans; the bit period is preserved, and the
counts are not evidence of lost UART frames.

## What the audit caught

Review found that the first clock observer could accept an image inventory
truncated from seven entries to one. The actual observations contained all seven
images and correct reload hashes, but the checker did not prove that every
transferred frame used a checked watchdog operand. The failed checker observation
and the original passing audit are retained.

The observer now checks the exact image and reload inventories, every reload's
image hash, the final loaded image, and the sensor/UART image lengths supplied to
the simulator. The unchanged 30 Linux executions and two watchdog probes pass
this stricter audit. All 24 deliberately corrupted capture copies are rejected.
The 38 focused migration, firmware, CLI, cleanup and display tests also pass.

## Reproduction and evidence

The [experiment guide](../../../experiments/max31855_clock40/README.md) gives the runner,
observer and negative-control commands. The compact
[result receipt](../../../results/max31855_clock40_20261029.json) records source, binary
and evidence hashes. Full raw observations are retained locally under
`build/max31855-clock40-20261029-01/`; a fresh clone does not contain that ignored
directory or the cached dependencies.

This run used the pinned local Linux container with network disabled. The kernel,
virtual SPI controller and repaired helper sources were cached. The current
specialized application, guests and read wrapper were compiled afresh. An older
cached specialized executable lacked later CLI and lifecycle repairs, so it was
not used. Boot-payload hashes bind the checked application to each execution.

The execution source snapshot contains the first observer. Its later correction
is identified separately in `full-01-reaudit.json`; no archived source or trace was
rewritten. Re-auditing that packet requires the explicit `--reaudit` option, which
accepts only the recorded earlier observer hash. All other source checks remain
in force.

The fixture loads replies between complete transfers and pauses simulated chip
time during guest or IPC waits. It does not model autonomous temperature
conversion, analog behavior, SDF delays, board wiring, packaging or silicon.
The 40 MHz candidate remains experimental; all production RTL, historical plans
and 20 MHz defaults are unchanged.
