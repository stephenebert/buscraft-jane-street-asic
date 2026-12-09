# Programmable legal clock stretching: bounded falsifier

Plan frozen before the first coupled-RTL execution on October 3, 2026.
This experiment tests an application candidate; it is not a new bug discovery,
new fault-injection technique, FPGA result or silicon qualification.

## Question and architecture

Can the unchanged programmable ASIC, after loading through its public host
interface, independently stretch a selected low clock period and expose the
published Freecores I2C bit-controller timing defect fixed by upstream commit
`8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e`? The old source is its immediate
parent `48d70f0d7bff743b258832ec728bec203c431bd6`. Source files, original notices,
upstream commit metadata and hashes are cached under
`build/strategy-freecores-20261003-01/`. No controller RTL is edited.

The ASIC runs `program.py`: observe the first falling SCL edge, wait for its
ordinary synchronized observation, pull SCL low, hold for a downloaded number
of core clocks, release, and halt. Its output data is always zero, and it enables
only the SCL output. The controller and ASIC are connected through actual
resolved open-drain RTL nets. No host command determines the assertion or
release after the program is armed. An independent event recorder reads public
ports and the resolved nets, not instruction-interpreter predictions.

The first gate instantiates the authentic **bit controller**, sends one WRITE
bit with SDA low, and measures its SCL pulse. It is deliberately a bit-controller
timing regression, not a complete addressed I2C transaction. No claim that this
isolated command constitutes a complete protocol-valid frame is permitted.

## Fixed matrix and verdicts

- Both clocks are 20 MHz (50 ns). Freecores prescaler is 9.
- Relative controller clock phases: 0, 12.5, 25 and 37.5 ns.
- Downloaded assertion widths: every integer from 1 through 40 ASIC clocks.
- A no-stretch control at each phase uses the same trigger program with falling
  edge 255, so it cannot trigger during the one-bit command.
- Both source revisions receive exactly that matrix: 328 executions total.
- Observe at most 1,000 ASIC clocks per bit command. Missing completion, unknown
  pin values, extra target pin ownership, controller arbitration loss, output
  high drive, an ASIC fault or malformed logs are experiment errors.
- Each actual target assertion must begin while resolved SCL is already low;
  the ASIC must not manufacture a falling SCL edge from a high bus. Assertion
  width must match the downloaded count times 50 ns. No host request or data
  changes, resets or output-disable changes may occur in the command interval.
- The measured completed SCL-high pulse is compared with the Fast-mode 600 ns
  minimum. This is a single timing requirement from I2C, not full Fast-mode
  compliance. No-stretch pulses must meet it in both revisions.
- A useful source-grounded result requires at least one old-revision pulse
  below 600 ns, with the identical programmed injection and clock phase meeting
  600 ns in the repaired revision. The repaired matrix must contain no failing
  pulse. Preserve every contrary result; do not revise the matrix or threshold
  after observing outcomes.

The controller's normal timing comes from its published five-phase divider.
Its nominal 400-kHz setting is only an initial expectation; report actual
measured pulse widths. The current gate does not measure a full clock period
or all minimum low intervals, and therefore must not claim full bus compliance.

## Stopping rule and useful next decision

Stop this candidate if the published defect does not reproduce, the injector
cannot produce a legal low extension without a host decision, the repair fails
the matched cases, or an independent observer disagrees with the report.
Fixes to a broken harness must retain the failed run and be documented before
rerunning the unchanged matrix. A passing gate justifies a later full-transaction
fixture and case generation/minimization; it does not establish those features.

The conventional comparator is capable event-relative RTL stimulus with the
same timing search and observer. No unique detection or productivity advantage
is expected from this gate. RIOT PHiLIP already supplies configurable first-byte
clock stretching; UVM and ordinary RTL benches already generate corner cases.
The potential product is a compact programmable pin engine executing independently
checked, replayable edge cases against an external controller. That later
external-controller portability remains unmeasured.
