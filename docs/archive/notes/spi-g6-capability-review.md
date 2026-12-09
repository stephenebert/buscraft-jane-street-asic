# Firmware fix or chip limit: completed SPI demonstration

September 26, 2026. The [predeclared experiment](../../spi-g6-capability-plan.md)
passes. The unchanged core has a supplied firmware witness at a 300 ns
response gap on the fixed matrix. A separate formal bound excludes the
complete task at 150 ns under the declared digital model. The 200/250 ns
gaps remain unanalyzed.

The contribution connects executable protocol firmware, independent
transaction observations and a chip-specific exclusion argument to distinguish
a firmware repair from a core limitation. It establishes no new proof method,
automatic synthesis, global optimum or first-invention claim.

## Results

The synthetic SPI task receives a full command, replies `80` for `A5` and
`00` otherwise, preserves exact host readback, meets 50 ns setup and hold,
drives only MISO, releases strictly before CS rises and completes paused
without fault. Each image receives 256 commands at four phases and two CS
launch offsets. The host provides no help during a frame.

| Supplied image at 300 ns | Passing transactions | Failures |
| --- | ---: | --- |
| Original early comparison | 2,042 / 2,048 | Six setup violations |
| Conservative comparison | 2,040 / 2,048 | Two setup, six response and six hold violations, overlapping in eight transactions |
| WAIT9 repair | 2,048 / 2,048 | None |
| Changed-write negative control | 2,040 / 2,048 | Eight wrong responses |

Only one new repair was attempted. It changes word 12 from `0x8006`
(WAIT SCLK high) to `0x2009` (WAIT 9); all other words and hardware stay
unchanged. This ordinary manual repair exploits the fixed prefix timing.
Its smallest observed setup/hold are **103.125 / 750 ns**, exceeding the
50 ns requirements by **53.125 / 700 ns**. These are sampled digital margins,
not guarantees for arbitrary SPI clocks.

In the displayed A5 half-cycle-phase example, the original returns the
correct byte with only 25 ns setup. The repair returns the same byte with
125 ns setup. Both preserve command readback. The generated HTML draws their
measured MISO transitions beside the required setup window.

All **8,192** primary RTL cases match the separate instruction model:
response, readback, flags, ownership, setup/hold, sample times, enables,
MISO transitions and whole-transaction verdicts. The independent bench and
input oracle do not import the model or old waveform generator; the aggregate
separately cross-checks their complete recorded input traces against that
generator. This cross-check is intentional and disclosed.

The unchanged early program passes all **2,048** positive-control cases at
350 ns. Shifting just the first reply edge by one core period while retaining
the declared 300 ns contract triggers **eight of eight waveform rejections**.
The complete run contains **10,248 RTL transactions**, including controls.

## Bound and scope

The fresh coupled-core query returns UNSAT through e2 and SAT at e3. The two
copies share all 1,024 immutable program bits and all 147 other initial state
bits. Instrumentation audits the actual RTL's declarations and sequential
assignment targets. Arbitrary common initial states include unreachable ones,
so the exclusion covers a superset of reachable states.

A4/A5 have identical prefixes but need opposite first response bits. At the
legal half-cycle phase, disclosure is L−T; captures are L−0.5T and L+0.5T;
instructions can first use the distinguishing input at L+1.5T. For the
150 ns gap, setup requires stability at L+2T, before the earliest different
driven output at L+2.5T. The explicit suffix-to-SPI embedding therefore
excludes a program satisfying the complete task for all commands and legal
phases. The SAT control is an arbitrary-state control, not a reachable full
SPI implementation or a feasibility result for another gap.

Four sampled phases do not establish continuous phase coverage. Neither
simulation nor SMT includes SDF, analog pads, jitter, variable synchronizer
latency or silicon measurements. Solver logs are reproducible evidence, not
separately checked proof certificates. The query is specific to this core
and task, not an arbitrary-protocol capability solver.

## Provenance and decision

The recorded result (`results/spi_g6_capability.json`, not included) retains the aggregate
report, source/artifact hashes, commands and local artifact root. All 14
measured source inputs match frozen commit
`8d7dc4ddd21fb0b0a4167a285ad8cfe0e65affcc`; the supplied image was frozen at
`e39daa284c6e088dfcaf5a92f5f77b5f6d155197`. All 68 aggregate artifact and
child-report hashes verify. The fresh full run took about 746 seconds on
local CPUs. Raw observations, formal logs and the page remain under
`build/capability-run-01/`. Generated files are retained locally; the
committed record hashes them and the [runner](../../../demo/capability/README.md)
recreates them in a fresh directory.

After the full run, a review fix moved the existing source-integrity guard
ahead of the formal-unknown early return. Three mocked control-flow tests
pass: unknown stays inconclusive, solver error stays an error, and concurrent
source changes override unknown with an error. This does not change the
measured success path, firmware, RTL, stimulus or proof. The numerical run
remains explicitly bound to the earlier frozen commit.

One failed required transaction would have defeated the firmware witness.
An undetected mutation, invalid stimulus, model/RTL discrepancy or satisfiable
answer at the excluded bound would have defeated the corresponding evidence.
The experiment survived these checks. It does not measure developer-effort
savings or superiority over ordinary manual reasoning.

Keep this as the signature demonstration for the engineering-integration
submission. Preserve the earlier [SPI originality decision](../../spi-capability-review.md)
and [conventional workflow comparison](workflow-comparison-review.md): neither
ordinary timing reasoning nor automatic refresh plus replay becomes a new
method because this repair passed. Production RTL, physical configuration,
earlier results and the five unrelated I2C working files are unchanged.
