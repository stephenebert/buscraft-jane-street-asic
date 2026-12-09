# Predeclared comparison of timing verification workflows

This plan and [the held-out contract](../examples/timing/uart_held_out.json)
are frozen before analyzing or simulating that program. The program was
constructed by reading the existing UART generator and instruction definition.
No timing checker, instruction model or RTL simulation was used to choose it.
It is a deliberately constructed held-out revision, not a regression discovered
in a real device or an independently submitted program.

## Exact revision

Start with the 16 instruction words in
[`uart_checked_revision.json`](../examples/timing/uart_checked_revision.json),
the previously evaluated 31-clock receive program. Change only zero-based word
4 from `0x200D` to `0x200F`, decimal 8205 to 8207. This increases the initial
WAIT operand from 13 to 15 additional core clocks. It delays the start-bit
validation and subsequent receive schedule by two clocks while retaining the
31-clock spacing of data samples and the existing control flow.

This represents a manual change to start-bit alignment, a different edit from
the earlier changes to the receive sampling period. No outcome is predicted.
Do not change this word, the input domain or the comparison criteria in response
to the first result. A discovered implementation defect must be documented;
fixing it requires a clearly identified rerun of both workflows.

## Declared input and acceptance contract

- Program: the exact 16 words in `uart_held_out.json`.
- Bytes: `[0, 1, 85, 127, 128, 166, 254, 255]`, fixed before execution.
- Frame: one 8-N-1 UART frame on P0, other protocol pins pulled high.
- Input bit periods: every integer from 480 through 520 inclusive, in units
  of 3125 ps. No other baud rates are covered.
- Core: an ideal 20 MHz clock and the existing deterministic two-stage input
  synchronizer. Input updates precede coincident core edges.
- Start: `32T + phase`, covering every point and open interval of the established
  common-phase event-order partition, with one representative per open interval.
- Observation end: frame start plus ten input bit periods plus 64 core clocks.
- Required result: the expected byte is available through public host readback,
  execution is paused without a fault, and all protocol output enables remain
  released throughout the frame and at observation end.

Both workflows must use the same program words, bytes, bit periods, starting
phase representatives, frame timing, observation end and acceptance conditions.
Compare case identities before accepting any performance result. The direct RTL
baseline should construct and check these independently of the instruction
interpreter. Its passing and failing cases must not be supplied by the model.

## Workflows and unchanged fixtures

The toolchain workflow analyzes the complete declared input family, exports its
counterexamples and selected passing controls, and independently replays that
evidence through the public RTL pins. Use the existing checker and replay-case
selection rules, without selecting a smaller evidence set for this benchmark.

The comparison workflow is a competent direct RTL test with independent UART
stimulus and assertions. It must run every declared byte, period and phase case,
observe the public status and readback interface, and check pin ownership. It
may reuse a loaded program and use event-driven simulation or batched execution
to reduce avoidable harness overhead. Describe such optimizations in the result;
the baseline must not execute every case in a separate simulator process merely
to manufacture a speed difference.

Keep these fixtures unchanged between workflows and repetitions:

- `src/programmable_output.v`, `src/project.v`, `test/tb.v`, and the ISA.
- Public loader, reset, START, status and RX readback semantics.
- The held-out program and contract, including command order.
- Core frequency, input ownership and settling conventions, and observation end.
- Python, simulator, dependencies, build flags and machine configuration.
- Existing instruction semantics, phase model and toolchain replay selection.

The new direct RTL fixture and comparison runner are benchmark infrastructure.
Record their source hashes together with the unchanged fixtures and contract.
Developing those fixtures does not make the held-out program a random or blind
sample of all possible firmware changes.

## Repetitions and recorded measurements

Target three complete repetitions of both workflows on the same machine,
sequentially with no overlapping benchmark runs. Alternate workflow order:
toolchain then direct RTL, direct RTL then toolchain, toolchain then direct RTL.
Use fresh result directories and apply the same declared simulator build/cache
policy in every repetition. Record that policy and include build/startup costs
in end-to-end time. If three runs are unaffordable, retain the frozen domain,
state the reason and actual repetition count, and label the smaller sample.

Report each repetition, the median and range, rather than only the best run.
Separate toolchain analysis, selected RTL replay and total time; separately
report direct RTL time. Record modeled cases, actual RTL cases, passing timing
rows, per-requirement failure counts, and every emitted witness's independent
reproduction result. Record machine and tool versions. Do not infer developer
time saved from runtime or lines of code.

Before interpreting speed, require agreement on the per-period envelope and
per-requirement case counts, plus successful independent reproduction of every
exported counterexample. Compare complete per-case verdicts when the runner
retains them. Report any discrepancy instead of tuning the input domain or
discarding cases. A program that passes everywhere is a valid benchmark outcome.

## What this experiment can establish

The comparison can establish correctness agreement and measured verification
cost for this held-out revision and declared input family. The direct baseline
executes every representative case in RTL; the toolchain uses an instruction
model for full enumeration and RTL for selected evidence. Those are different
assurance paths, so fewer RTL executions alone do not establish equal assurance.

Any speed ratio applies only to the reported implementations, workload and
machine. It does not establish superiority over every optimized RTL, formal or
symbolic technique. The selected eight bytes are not all byte values. Timing
between unlisted bit periods, jitter, independent pin skew, variable
synchronizer latency, metastability, pad effects and silicon measurements remain
outside scope. This is neither automatic repair nor evidence of first invention
or competition-selection odds.
