# Matched programmable device result

September 24, 2026. **Stop the parallel rule-table proposal before RTL.** The
two complete selected behaviors work in cycle models, but an ordinary
sequential interpretation uses exactly the same rule program and comfortably
meets the frozen timing requirement. This meets the predeclared stopping rule;
it does not establish either implementation's mapped area.

The [contract](../peripherals/programmed-device-contract.md) was written before evaluation.
Independent review then identified and recorded the sequential rule scanner
before results were measured. The 100 kHz serial rate was not changed to favor
any controller. Production chip RTL and existing experiments remain intact.

## What was built

One [generic action datapath](../../../experiments/device_behavior.py) loads either
the complete selected TMP117 behavior or an explicitly constructed SPI FIFO.
Both use encoded, writable operations and configuration. There are no sensor
execution callbacks: the profile builder creates words before execution.
The same runtime methods implement both profiles.

The common facilities are eight 16-bit registers, a 19-bit free-running timer,
an eight-entry 16-bit FIFO, atomic response snapshots and updates, and an
output lookup table. Each 128-bit action bundle contains up to three 40-bit
operations. Timer expiry runs its configured bundle before a simultaneous
bus commit. Serial control chooses an action early, but its operands and
response are taken from live state at commit. Configuration validation uses
the captured request-time busy bit.

The [shared wire fixtures](../../../experiments/device_frontends.py) implement the
declared I2C register and SPI command formats, with two-stage input sampling.
They exercise device behavior; they are not proof of arbitrary new wire
protocols or a replacement for the competition chip's programmable pin core.
There is no UART experiment here. SPI output enable has a common direct-CS
mask, while state transitions consume synchronized CS.

Three controllers feed that identical datapath:

- A four-row parallel priority match table resolves a captured request in one
  clock.
- An ordinary 16-bit sequential accumulator controller executes encoded loads,
  masks, comparisons and branches. Independently optimized decision trees
  share tests; it is not forced to use the old pin core's limited ISA. It uses
  the same generic action facilities for register and queue effects.
- An ordinary sequential rule scanner fetches those same four table rows in
  priority order, using one comparison at a time and a two-bit row PC.

All executable images are included in the
[comparison report](../../../results/device_comparison.json). Programs are replaced
while stopped; the workloads do not run concurrently and require no host
interventions during execution.

## Results and costs

| Controller | Control storage required across the two profiles | Maximum sensor preparation | Maximum FIFO preparation |
| --- | ---: | ---: | ---: |
| Parallel rule table | 4 × 64 = 256 bits | 1 clock | 1 clock |
| Sequential accumulator | 28 × 16 = 448 bits; 512 with power-of-two capacity | 24 clocks | 14 clocks |
| Sequential rule scanner | 4 × 64 = 256 bits | 4 clocks | 4 clocks |

The I2C ACK decision and SPI response-start decision both allow 100 clocks.
The scanner consequently has at least 96 clocks of preparation margin. The
processor also meets both workloads. Neither needs the parallel table's
one-clock selection to satisfy the declared contract.

The processor programs contain 28 sensor words and 18 FIFO words, including
literal fetches. The report keeps the ISA's 64-word upper bound separate from
the actual capacity needed by these two programs. The scanner needs two extra
PC bits and a fetch mux; the parallel table needs four parallel 28-bit masked
comparators and priority selection. Equal program storage does not mean equal
logic or total state.

The explicit architectural inventory totals 1832 bits for parallel selection,
1834 for scanning and 2049 for the exact-capacity sequential processor. These
are conservative declared payload/state budgets, **not synthesized flip-flop
counts or chip area**. They include the common 1024-bit action memory, data,
FIFO, timer and response state, both framing-state budgets and configuration.
Reserved bits and unused-state optimization have not been synthesized.

The report separately lists unmeasured common logic: operation source muxes,
mask ALUs, two action-selection paths, timer/bus collision forwarding, queue
updates, framing and configuration transport. The model loads setup directly;
there is no implementation or cost result for a serial setup transport.
Pads, clock/reset distribution, routing, timing closure and power are also
unmeasured. A complete mapped-area comparison was deliberately not started
after the representation failed the earlier screening criterion.

## Verification and a falsifier

The [pin gate](../../../results/device_pin_gate.json) passes **29 cases on all three
controllers**, totaling **5,448,435 clocks per controller**, or 16,345,305
controller clocks. Independently resolved pin instances receive the same
controller actions. Sensor expectations use the existing absolute-deadline
reference; FIFO expectations use a separate absolute-time list model.

This includes eight sensor lifecycle cases across four old/new word pairs,
five configuration-read boundary offsets -2 through +2, one temperature
midword completion, seven malformed/abort sensor cases, and eight FIFO cases.
The full 310000-clock conversion runs during idle and stalled bus periods.
FIFO cases exercise empty snapshots followed by arrivals, partial and zero-data
aborts, full queues, producer/pop ties, stalled clocks and invalid commands.

The pin-boundary matrix is narrower than the earlier forty-case sensor gate;
that whole historical matrix was not rerun. A separate
[behavior suite](../../../test/test_device_behavior.py) checks both registers at
expiry offsets -2 through +2 and supplies captured-busy, shutdown/expiry,
output-polarity, one-clock timer and producer/snapshot ordering cases using
shorter periods. All **26 dispatch/behavior tests pass**. The comparison
report hashes those test sources but does not itself execute that suite.

All **nine test-only mutations** are rejected: early response capture, early
FIFO removal and using live rather than captured busy, each on all three
controllers. These show the tests detect the specific ordering errors at
issue; they do not demonstrate exhaustive protocol correctness. Shared
frontend/datapath code remains a source of correlated implementation risk.

The control comparison checks **163840 input cases** across both profiles,
including every 16-bit sensor configuration word with both busy values and
all event/address classes with four data probes. It is not an enumeration of
all 2^28 contexts. Each controller agrees with independently written expected
selection. The reporter rejects stale source hashes and missing scanner
coverage; deliberate evidence mutations check those failures.

Review found one test-harness defect: a zero-data SPI abort was incorrectly
expected to take a snapshot when CS deasserted on the command's final falling
edge. The corrected expectation gives deselection priority, records no
snapshot/finish, and verifies that the next full read retains the FIFO head.

## Originality judgment

The [primary-source review](../peripherals/programmed-device-prior-art.md) identifies close
precedents in TMC8100, eTPU and OpenTitan. Separation of framing and programmed
actions, autonomous timer effects and atomic register semantics are known.

The experiment establishes reusable behavior within two declared formats and
detectable race failures. It does not establish an original architecture.
The strongest small falsifier is the sequential rule scanner: the proposed
representation is already executable as ordinary microcode with identical
program storage and adequate response time. There is no supported reason to
add the parallel selector to the production chip for these workloads.

This rejects the proposed representation advantage under the frozen gate,
not every possible programmable peripheral architecture. It does not prove
scanner area is smaller, rule out a different speed/cost tradeoff elsewhere,
or predict competition selection. Preserve the two workloads and their
regressions; do not continue this branch by adding more ordinary device
features or changing the serial rate after seeing the result.

Reproduce from the repository root:

```sh
.venv/bin/python -m pytest -q test/test_device_dispatch.py test/test_device_behavior.py
python3 -m experiments.device_pin_gate
python3 -m experiments.device_comparison
```

The final report verifies the pin report against current implementation and
oracle hashes before accepting it. No new RTL or physical checks are claimed.
