# Clock-stretch timing candidate: useful mechanism, failed acceptance gate

October 3, 2026. **The frozen 600-ns conformance-failure gate did not pass.**
The authentic old Freecores controller shortens its SCL-high pulse after the
programmable ASIC stretches SCL. The upstream repair preserves more high time.
Neither revision violates 600 ns on the declared matrix. Keep this result;
do not claim controller data loss, full I2C compliance failure or a successful
adaptive test generator.

## Observed results

| Actual controller revision | Cases | Minimum measured HIGH | Below 600 ns | No-stretch HIGH |
| --- | ---: | ---: | ---: | ---: |
| Parent `48d70f0` | 164 | 613.5 ns | 0 | 1,000 ns at all four phases |
| Repair `8d3edbc` | 164 | 963.5 ns | 0 | 1,000 ns at all four phases |

The 137 matched cases with a shorter old-controller pulse reproduce the
published shortening mechanism. That does not satisfy the predeclared failure
threshold. The matrix, prescaler, phases and criterion were not adjusted after
the result. This rejects this particular proposed demonstration, not every
possible application of programmable event-relative stimulus.

Across all 328 cases and 2,608 recorded public-port observations, the target
asserts only during an existing controller-driven LOW, drives zero rather than
high, and releases after exactly the downloaded hold count times 50 ns. The
observed assertion latency is 211.5–249 ns after the selected falling edge.
No critical-interval host request/data change, reset, deselection, extra output
ownership, arbitration loss, or ASIC fault was observed. The complete program
is loaded through public host pins before the command; no host decision chooses
the release time. Actual low extension can be shorter than the programmed
assertion because part of it overlaps the controller's normal LOW.

The independent observer uses resolved `tri1` nets and public output enables.
Event timestamps include the original controller's `#1ns` delays; this is not
a 50-ns sampled estimate. Digital pullups have no analogue rise time. The
unchanged controller bit module receives one WRITE-bit command. There is no
addressed byte/frame, minimum full-period or complete low-time compliance claim.

## Saved runs, audit and preservation

- `build/clock-stretch-race-preflight-01/` is the first coupled execution. Its
  source snapshot and `source-preservation.json` retain every measured runtime
  input before the launcher was improved.
- `build/clock-stretch-race-preflight-02/` repeats the **unchanged** matrix using
  an explicit offline source cache and a copied, read-only runtime source tree.
  Both raw observation files are byte-identical to run 01. This repeat verifies
  source portability, not an additional independent hardware experiment.
- Each run retains simulation logs, exact public observations, executable build
  outputs, source identities, controller notices and cached container metadata.
  `audit.json` records source/artifact hashes, all decoded case metrics and the
  negative gate verdict. The audit does not import the instruction model.
- Four corrupted-receipt controls are rejected: altered host data, driven-high
  output, altered assertion duration and a missing resolved clock pulse.
- `build/clock-stretch-race-review-01/review.json` records byte-identical repeats,
  production-file identities and refusal to overwrite the second run, with all
  existing output files preserved.

The production RTL is unchanged. This is digital RTL, not a new routed build,
FPGA execution, analogue model or physical measurement. Prior project evidence
and source files remain intact. The stopping rule is honored: no automatic
search/minimization, new prescaler sweep or subsequent controller case is added
to turn this result into a favorable one.

## Reproduce the bounded gate

Use the existing cached Linux ARM64 reviewer image identified in `run.py`, local
Docker Desktop and Python 3. The controller cache must contain `manifest.json`
and all ten exact old/fixed Verilog files listed by that manifest. The launcher
has no source-download fallback and reports a missing/mismatched path as an
error. Run from the repository root with new output paths:

```sh
python3 experiments/clock_stretch_race/run.py \
  --source-cache build/strategy-freecores-20261003-01 \
  --output build/clock-stretch-race-reviewer-01
python3 experiments/clock_stretch_race/audit.py \
  build/clock-stretch-race-reviewer-01
```

A successful execution/audit means the evidence is valid. Its separate
`useful_conformance_failure_gate_passed` field is **false** for the recorded
result. Do not equate a simulation suite's green result with passing that gate.

The original upstream copyright and permission/disclaimer statements remain
in every cached RTL file. Source attribution:
[Freecores repair](https://github.com/freecores/i2c/commit/8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e).
Related prior art includes
[PHiLIP first-byte stretching](https://github.com/riot-appstore/PHiLIP/blob/3b0ef28b7ecb465a06ed75d9da2e525bb12930e4/tools/mmm/i2c.yaml)
and conventional constrained stimulus plus independent protocol observers.
This experiment establishes no new fault-injection method or advantage over
those capable approaches.
