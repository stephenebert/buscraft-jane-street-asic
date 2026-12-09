# FT232R UART: a source-grounded firmware witness

September 26, 2026. The unchanged 20 MHz core receives isolated commands at
the FT232R's documented 3-Mbaud setting after a one-word firmware repair.
All 24,576 valid-frame cases and all 800 malformed-frame cases pass for the
repair. The original nearest-integer timing program produces 256 wrong-byte
results and falsely accepts 240 bad-stop frames in the same declared matrix.
This is ideal digital evidence, not measured adapter interoperability.

## Recorded result

The source-bound record (`results/uart_ft232r.json`, not included) binds the completed
aggregate to source commit `fa4ce14d3019728987236ed96034b576ccadfa15`.
The [plan](../../uart-ft232r-plan.md), contract, baseline, repair and mutation were
frozen earlier at `c8b3645c01f202007529950fb3aa498d3131b09e`, before simulation.
No production RTL, protocol generator or physical configuration changed.

| Program | Valid frames correct | Bad stops rejected | Short starts rejected |
| --- | ---: | ---: | ---: |
| Original seven-clock schedule | 24,320 / 24,576 | 528 / 768 | 32 / 32 |
| One-word alignment repair | 24,576 / 24,576 | 768 / 768 | 32 / 32 |
| Removed stop-check control | 16 / 16 | 0 / 768 | Not part of this control |

The normal matrix has **51,536 observations**. Independent model and RTL
agree on every case identity, public result, input event, pin transition and
requirement verdict. All ownership requirements pass. A separately counted
input with one symbol boundary shifted by a core period is rejected solely
for its waveform discrepancy. The aggregate exits zero with status
`complete`; local elapsed time was approximately 43 seconds, not a benchmark.

One concrete valid-frame failure sends `00` at 3.005 Mbaud, starting T/16
after a core edge with offset 32T. The original reports `80`; the repair
reports `00`. Each of the 128 bytes whose most significant bit is zero
shows this failure at that rate/phase with both arming offsets. Completion
status alone would miss it: the original still reports successful pause.

For malformed stops, the source holds the entire stop interval low and
returns high at its end. The original sometimes checks following idle
instead of the stop symbol. The repair rejects all 768 declared examples.
The deliberately removed stop check accepts all 768 while decoding their
bytes correctly and passing its 16 valid sanity cases. Thus a checker that
only examined received data would wrongly accept this control.

## Requirements from a primary source

The [FT232R v2.15 manufacturer datasheet](https://www.ftdichip.cn/Support/Documents/DataSheets/ICs/DS_FT232R.pdf),
document FT_000053, April 4, 2019, supplies the mode on page 1, oscillator
and baud generation on pages 13–14, and the 11.98/12.00/12.02 MHz internal
oscillator limits in Table 5.14 on page 17. The downloaded PDF's SHA256 is
`27dd8faaa79c9f61c8d03beb9d0e1d1f1b228aa37ea42294442edd487547fbd0`.
Page 15 specifies 4.0–5.25 V VCC for internal-oscillator use. These source
operating conditions do not establish electrical compatibility with the ASIC.
[Provenance](../../../experiments/uart_ft232r_source.json) records the exact document.

The 12 MHz oscillator is multiplied by four; the divisor-one UART uses a
16-times clock. That derives 2.995, 3.000 and 3.005 Mbaud, or exact bit
periods of 200000/599, 1000/3 and 200000/601 ns. Treating every bit within a
frame as having the same period is an explicit inference. The source
provides no edge-jitter bound. FTDI's separate ±3% baud-divisor guidance is
not used as an oscillator specification.

The valid-frame matrix covers all 256 bytes, those three rates, 16 phases
jT/16 and arming offsets 32T/47T for both original and repaired images.
Malformed-stop controls use the eight bytes declared before execution;
short-start controls use a one-core-period pulse. Frames are isolated and
the host rearms the chip between them. This does not demonstrate streaming
reception, a FIFO or repeated back-to-back frames.

## Why the repair works

Both firmware images have 16 words. Word 8 changes from `0x2004` (WAIT 4)
to `0x2003` (WAIT 3). The existing seven-clock spacing between data samples
remains; only initial alignment advances by T = 50 ns. Start validation and
the watchdog remain intact. This is a manually derived, ordinary UART
timing repair; neither fractional timing nor automatic synthesis is needed.

A separate restricted instruction decoder derives the schedules from the
exact words. Let c be the first capturing core edge at or after the raw
start transition. With the declared two-clock input history, the original
consumes data from c+(10+7i)T and checks stop at c+66T. The repair consumes
data from c+(9+7i)T and checks stop at c+65T, for i = 0..7. Both check start
at c+3T. These identify raw-input sample times, not instruction retirement
times, which occur two clocks later.

Over all starting phases and the entire constant-baud interval, the derived
smallest margins to the intended symbol boundaries are:

| Image | Data-window margin infimum | Stop-window margin infimum |
| --- | ---: | ---: |
| Original | −4.991680532 ns | −22.212978369 ns |
| Repair | 45.008319468 ns | 27.787021631 ns |

Positive margins establish a schedule-window fit under the calculation's
ISA, ideal-clock and fixed-synchronizer assumptions. These are analytical
values, not internal sample timestamps measured from RTL, and the calculation
is not a mechanically proved equivalence to the core. The RTL matrix remains
sampled evidence. No all-program exclusion or optimum is claimed for UART.

## Independence, controls and reproduction

The standalone RTL bench has no ISA decoder or internal DUT probes. It
loads words through public host pins, constructs its own rational-period
waveform, records resolved inputs, checks output enables throughout, and
reads RX only when stopped or paused. Host command/data are stable before
request; no host operation assists a frame. STOP and idle settling precede
each START. Observations are taken before cleanup.

The instruction model separately uses exact rational input events. The RTL
uses nearest-picosecond times. Every event must preserve its first capturing
edge and exact coincidence with core edges; the observation end must preserve
its last core edge. All rounding audits pass. Repeated equal-valued symbol
boundaries are retained as well as actual transitions, so the input audit
checks the complete declaration.

The final harness review also required baseline short-start rejection as a
success condition; permitted baseline data/stop failures do not excuse that
control. A separate cancellation check verified that interrupting the
aggregate reaps the simulator's process group. Neither is an extra physical
measurement.

Run `.venv/bin/python demo/uart-ft232r/run.py --output build/uart-ft232r-new`.
The [demo instructions](../../../demo/uart-ft232r/README.md) specify dependencies and
outputs. The recorded raw evidence is in `build/uart-ft232r-run-01/`; its
aggregate SHA256 is
`69e565e3900182b2405564342c5a00470778017e482fb9d8565ac47a55068fe1`.
All declared source files match the frozen Git revision; all artifact and
child-report digests verify. Large raw files remain local and reproducible.

A follow-up test record (`results/uart_ft232r_testing.json`, not included) preserves a
fresh full run at `f8e027b`, with identical experiment source bytes. All
51,536 normal observations and the shifted-input control reproduce
byte-for-byte, including raw RTL records; the generated page is also
identical. Reusing its output directory is refused without modifying any
file. All seven local evidence links return HTTP 200 with exact file content.

Seven aggregate control-flow tests pass across 24 synthetic executions:
one successful control and 23 required refusals. They test missing/duplicate
records, mismatched observations, failed repair/control obligations, missing
waveform rejection, child errors and a source change during execution.
Child execution and Git metadata are mocked; parsing, comparison, acceptance,
hashing and rendering are real. These tests add no physical measurements.

One required repair failure, a model/RTL disagreement or an undetected
declared mutation would defeat this witness or its supporting evidence.
The predeclared falsification checks passed without changing the task or
trying the fallback schedule. Stop this experiment here.

This strengthens the practical submission case with a manufacturer-derived
UART task alongside the [synthetic SPI capability result](spi-g6-capability-review.md).
The signature remains the inspectable distinction between a working supplied
program, a conditional chip limit and an unknown answer. Existing prior-work
findings and negative results stand. Actual hardware, voltage levels, pads,
jitter, metastability, variable synchronizer latency and SDF remain outside
this experiment. It establishes neither a new UART method nor competition
selection.
