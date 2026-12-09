# Timing evidence for downloadable SPI programs

September 21, 2026. This experiment checks a concrete distinction: a program
can return every byte correctly while violating its receiver's setup time.
The deliverable connects executable instruction words, an explicit timing
contract, reproducible input waveforms, and independent RTL pin measurements.

Run from the repository root, with `test/requirements.txt` and Icarus installed:

```sh
python3 tools/check_spi_timing.py
```

The runner writes `results/spi_timing_contract.json`. Full replay inputs, measured
transitions, simulation results and logs are under `build/spi-timing-contract`.
It deletes stale simulation results, checks exact test and case identities,
compares all expected observations, and records input and artifact hashes.

## Same chip, two programs, one receiver contract

The baseline is the existing `spi_target_program()` without edits. It receives
one command byte and echoes all eight bits during the following eight clocks,
with CS asserted throughout. The separate experiment generator changes only the
order of two instructions in the reply loop:

```text
Baseline:   WAIT SCLK low; SHIFT MISO; WAIT SCLK high; LOOP
Correction: SHIFT MISO; WAIT SCLK low; WAIT SCLK high; LOOP
```

Both occupy 22 of the chip's 64 instruction words. The correction prepares
the next response bit after the previous rising edge has been observed. Its
subsequent low-then-high waits still prevent counting that same clock twice.
The first reply also pays the receive-loop, COPY and COUNT overhead.

The chosen receiver requires MISO to be driven and stable for at least one
core period before and after each of the eight response rising edges. At the
20 MHz target clock that is 50 ns setup and 50 ns hold. This is a declared peer
contract, not a universal SPI specification. It permits a data change during a
high phase once hold time has elapsed. A peer requiring changes only after
falling edges needs a different program or contract.

The baseline generator promises high and low phases of at least 12 core clocks.
Testing high=5 and low=4 deliberately asks for a tighter contract. A failure
there does not invalidate the existing documented generator. The 12/12 case
is included as a positive control.

## Analysis and independent replay

`tools/spi_timing_contract.py` interprets a supported subset of the current
ISA, including separate RX/TX registers, output enables, watchdogs and the
two input synchronization stages. It decodes the actual program words and
rejects unsupported or reserved encodings. Host loading is outside this model.

The analysis enumerates all 256 command bytes and all 81 high/low combinations
from 4 through 12 core clocks. It checks two phase classes for each combination:
phase zero and the open interval between successive core edges. That is 41,472
byte/phase classes per program, or 82,944 across both programs.

All external events share one phase and have integer-cycle separations. Within
the open phase interval, the input samples at each core edge are identical.
The complete machine state and output-transition edges therefore remain the
same by induction. External sample times move with phase. Setup has slope +1;
hold has slope -1, unless its observation is censored at the end of the trace,
which moves with the sample. The checker evaluates the corresponding infima.
For a censored observation it reports a conservative hold bound, not an exact
future transition time. Both compared programs release MISO within the trace.
It separately checks phase zero with the explicit order external change,
core execution, peer sample. This is an analytical event-order argument,
not a machine-checked proof or a claim about coincident physical edges.

`test/test_spi_timing_contract.py` imports no timing interpreter and reads no
internal RTL registers. It downloads each supplied program using host pins,
drives the independently scheduled SPI waveform, observes resolved MISO and
output enable, then reads the received command through the host interface.
Setup and hold reset on either a value change or an enable change. A floating
high cannot pass as valid driven data.

The replay set includes every byte at both representative phases for high=5,
low=4, plus near-boundary phases and conservative 12/12 controls. The runner
requires exact agreement on response byte, command readback, all eight setup
and hold observations, sample timestamps, drive validity and terminal status.
Known failing cases are supposed to reproduce their failures; a passing
experiment does not mean the baseline meets the tighter timing contract.

## Recorded result

The [recorded run](../../../results/spi_timing_contract.json) analyzed 82,944 byte/phase
classes and matched the model to RTL exactly for all 1,096 replay cases,
including expected timing failures. The analyzer and existing protocol-generator
unit checks passed 57 tests.

| Measure | Baseline | Correction |
| --- | ---: | ---: |
| Program words | 22 | 22 |
| Passing high/low pairs in the declared 4..12 grid | 71 of 81 | 80 of 81 |
| Setup infimum at high=5, low=4 | 0 core periods | 1 core period |
| Hold infimum at high=5, low=4 | 8 core periods | 4 core periods |
| Wrong reply or captured bytes in that analyzed 5/4 case | 0 | 0 |

For command `A6`, high=5, low=4 and phase=1/16 of a core period, independent
RTL observations give:

| Event | Baseline | Correction |
| --- | ---: | ---: |
| First response rising edge | 5603.125 ns | 5603.125 ns |
| MISO changes to the first response bit | 5600 ns | 5550 ns |
| First-bit setup | **3.125 ns, fails** | **53.125 ns, passes** |
| Echoed byte and host command readback | `A6` | `A6` |

Both satisfy the chosen hold requirement. Both also pass the original
conservative 12/12 control. The corrected program still rejects 4/4 over all
bytes because leading-one commands have inadequate first-bit setup. A command
whose leading zero was already stable can pass that same timing case; the
checker correctly measures electrical stability rather than the retirement
time of an instruction that leaves the pin unchanged.

## Scope

The result covers ideal, deterministic, digital synchronization under the stated
waveform family. It excludes jitter, independently skewed input pins, variable
synchronizer delay, metastability, pad delays and loading. In particular, a
one-period setup infimum provides no additional physical delay allowance when
the receiver requires a full period. Mapped timing and physical measurements
are separate gates.

This compares two manually supplied schedules. It is not automatic repair or
a claim of globally optimal firmware. Instruction scheduling, timing checks
and event-order partitioning are established techniques. The experiment is the
first end-to-end toolchain milestone; its broader practical and competitive
value remains to be established.

The [earlier SPI study](spi-response-experiment.md) used a proposed ISA and a
one-bit-dependent reply in a software model. This experiment instead uses the
implemented ISA, a full-byte echo, and independent RTL replay.

## Candidate replay

For the two-engine candidate, use an explicit profile and a new output file:

```sh
python3 tools/check_spi_timing.py --hardware-profile flex-v2 --engine 1 \
  --output results/spi_timing_contract_flex_engine1.json
```

This runs the same declared timing comparison through the selected candidate
pin bank and its UI-based loader. The original default remains `legacy-v1`.
The narrower migration suite is documented in
[program timing contracts](program-timing-toolchain.md#candidate-profile-two-engines-and-128-words-each).
