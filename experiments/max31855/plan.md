# MAX31855 firmware feasibility

Recorded 2026-10-17 before implementation or execution. Preserve engineering
baseline `39baefd6d366a2acd9d109141b951e8599530738`, production RTL, constraints,
existing examples and release evidence. This experiment uses local simulation;
both repositories stay private and no hosted workflow or spending is needed.

## Question

Can one existing Buscraft engine supply complete, configurable 32-bit MAX31855
read frames without host service during a frame, abandon short reads, and
release a stalled transaction on a deadline while its peer continues UART?
This is the feasibility gate for a later Linux/application experiment, not
that integration itself or a new sensor fault discovery.

The manufacturer's [Rev. 5 datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/MAX31855.pdf)
defines D31:18 signed thermocouple quarter-degrees, D16 aggregate fault,
D15:4 signed cold-junction sixteenth-degrees, D2:0 short-to-VCC,
short-to-ground and open-circuit faults; D17 and D3 are zero. SO presents
the first bit after CS falls; subsequent bits change after falling SCK.
The initial result is supplied by the test; no analog conversion, conversion
timer, power-up timing or fault detection circuitry is emulated.

## Acceptance fixed before running

- Use existing instructions, at most 128 words in one engine; UART occupies
  the other. Only the sensor's SO output and the UART output may be enabled.
- A profile supplies one constant 32-bit result repeatedly. Different profiles
  are loaded between simulation runs; changing values during acquisition is
  outside this first gate. No host request, resume, reload or reset during
  the observed sensor traffic.
- 20 MHz core, SPI mode 0, MSB first. Accepted SCK high/low, CS setup, final
  clock-to-deselection hold and CS-high gap are each at least **64 core clocks**
  (3.2 us); nominal SCK **156.25 kHz**. The first bit must be available before
  the first sampling edge. At least 50 ns driven setup and hold at every
  sampled bit, including byte boundaries.
- SO releases within **16 core clocks / 800 ns** of CS rising and remains
  released through deselection. This is a deliberately slower, exclusive-bus
  digital contract, NOT the manufacturer's 40 ns output-disable guarantee
  or a drop-in electrical replacement. Firmware input sampling has latency.
- START with CS low must remain undriven until a deselection. Successful full
  and truncated reads automatically rearm; SCK need not toggle after abort.
- LIMIT is armed once per selection with operand 64: **16,384 core clocks /
  819.2 us** after arming. A selected stalled transaction must fault and clear
  output enables within that budget plus 16 clocks from physical CS falling.
  Require the fault no earlier than the budget. Expiry is not counted as
  successful abort recovery. Automatic abort cases leave at least 16 clocks
  before expiry. Host restart after a watchdog fault is outside this gate.
- Idle deselection beyond the watchdog interval must not fault.
- UART's output and enable trace must equal a paired isolated execution at
  matching clock offsets; independently decode repeated 8-N-1 bytes `BC` at
  156,250 baud. Require complete frames spanning the sensor experiment.
- Source hashes must bind to the frozen three production RTL files. Retain
  exact HEX, plan hash, source snapshots, tool identities, commands, traces,
  audits and failures. Reject changed source during execution.

## Matrix

Use both engine assignments, nondefault maps and four external phases (1,
13, 27 and 49 ns after the falling core edge). These representative digital
phases are not exhaustive asynchronous, metastability or analog coverage.

Eight valid profiles: +25.25 C/+20 C, -10.25 C/+20 C, +1250 C/+85 C,
-250 C/-8.0625 C, 0 C/0 C, and open, ground-short, VCC-short fault patterns
with aggregate fault set. Normal complete reads repeat. For two complementary
raw patterns, abort before and after each of the 32 rising clock edges and
follow every abort with a complete read. These two transport patterns need
not describe meaningful sensor data; keep them separate from sensor profiles.
Also abort at clock offsets 1..12 after byte-ending rising edges 7,15,23,31,
then perform full reads. Include zero-clock selections and long idle.
Separate stalls after 0, 8, 16, 24 and 31 rising edges end in watchdog faults.

Independent public-pin audit must check actual stimulus placement, bits,
drive ownership, setup/hold, release, statuses, deadlines and UART. It must
not import the firmware generator or an instruction interpreter. Check
temperature/fault decoding against literal expected values as well as raw
words, avoiding generator/oracle self-agreement.

Negative firmware controls: clear aggregate fault, reverse output bit order,
remove active CS checks, disable the selected-frame watchdog. Each must fail
its corresponding observation. Retain their traces as expected failures.

## Decision

Pass only if every accepted case and paired UART comparison passes and all
four wrong controls fail for their intended reasons. Do not relax timing or
acceptance after a failure; retain it and repair firmware or report the limit.
No claim of arbitrary MAX31855 timing/conformance, Linux behavior, SDF/routed
execution, physical hardware, originality or superiority follows from this gate.
