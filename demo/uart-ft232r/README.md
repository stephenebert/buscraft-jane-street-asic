# A published UART mode, repaired in firmware

This second practical case asks whether the unchanged 20 MHz chip can receive
one isolated 8N1 command at the FT232R's documented 3-Mbaud setting. The task,
ordinary comparator, one-word repair and controls were committed before
simulation. The [plan](../../docs/uart-ft232r-plan.md) states the source,
assumptions and stopping rule. This README describes reproduction, not a
recorded result.

## Run locally

From the repository root:

```sh
.venv/bin/python demo/uart-ft232r/run.py --output build/uart-ft232r-new
```

Use Python 3.9 or later; only its standard library is needed. The local OSS
CAD Suite must provide `iverilog` and `vvp`, including their runtime files,
under `build/tools/oss-cad-suite/bin/`. Install a suite matching the operating
system and CPU. No GPU, SSH, board or remote computation is used. The reports
record tool versions.

Choose a fresh output directory inside the checkout. Existing output is
refused. A successful aggregate requires exit zero and report status
`complete`; it produces:

- `index.html`: the local demonstration page.
- `report.json`: complete-case agreement, source identities and artifact hashes.
- `contract.json`, `programs.json`, `source.json`: the frozen requirements,
  instruction words and manufacturer-source provenance.
- `model/` and `rtl/`: independent observations and reports.
- `margins/`: a separate instruction-schedule calculation with exact fractions.
- `shifted/`: the intentionally mistimed-input control and its rejection.

Baseline and mutation failures are intentional observations. The repair must
pass every obligation; the mutation must falsely accept malformed stops while
passing its valid sanity cases. The shifted-input child must report its
waveform error; that expected child exit 2 is checked by the aggregate.
An aggregate error, timeout or disagreement provides no compatibility or
impossibility conclusion. Keep its directory for diagnosis.

To test the aggregate's handling of corrupt or incomplete evidence:

```sh
.venv/bin/python -m unittest discover -s test -p test_uart_ft232r_runner.py -v
```

These tests use temporary synthetic child reports and mock tool execution
and Git metadata. They exercise the actual parsing, comparisons, acceptance
gates, source hashing and HTML renderer, with one successful control and
23 required refusals. They complement the full simulation; they do not
replace it or require existing build artifacts. Follow-up tests included
a fresh full rerun and output-preservation checks. The original report
`results/uart_ft232r_testing.json` is outside this checkout.

## Declared experiment

The source is the [FT232R v2.15 datasheet](https://www.ftdichip.cn/Support/Documents/DataSheets/ICs/DS_FT232R.pdf).
Its internal oscillator limits derive constant rates of 2.995, 3.000 and
3.005 Mbaud. Constant spacing within a frame is a modeling assumption, not
a manufacturer jitter guarantee. The ASIC clock is ideal.

Each valid frame must yield the exact public RX byte, pause without fault,
and leave every protocol output disabled throughout. Bad stops and one-clock
start pulses must fault. The host loads, starts and reads through public pins,
with no assistance during reception. It rearms between isolated frames.

The ordinary comparator is the existing `uart_rx_program(7)` image. The
manually supplied repair changes only word 8 from `0x2004` (WAIT 4) to
`0x2003` (WAIT 3), advancing data/stop samples by one core clock without
changing start validation. Both images remain 16 words. The mutation changes
the repair's stop check into an unconditional jump to success.

The fixed primary matrix is all 256 bytes × three rates × 16 phases × two
arming offsets, for each original/repaired image: 49,152 valid frames. There
are also 2,304 bad-stop cases, 64 short-start cases and 16 valid mutation
controls: **51,536** normal observations. One additional shifted input is
counted separately and must be rejected by its waveform audit.

The standalone RTL bench constructs inputs independently, loads actual
instruction words and observes public signals without internal DUT probes.
The separate instruction model uses exact rational input times. Nearest-ps
RTL rounding must preserve both capture order and coincidence with core
edges. The aggregate compares complete case identities, public results,
input events, transitions and requirement verdicts.

The analytical calculation decodes the supplied instruction words and checks
sample windows over the continuous constant-baud interval and all starting
phases under its stated ISA and synchronizer assumptions. Those are derived
schedule margins, not measured RTL sample timestamps or a mechanically
proved RTL-equivalence result.

## What would disprove the result?

One required repair case with wrong readback, invalid completion, an accepted
malformed frame or enabled protocol output defeats its claimed matrix
coverage. A model/RTL disagreement, an undetected stop-check mutation or an
unrejected shifted input defeats the corresponding evidence. The requirements
and program words must not change during the run.

This demonstrates isolated command capture, not continuous-stream buffering.
There is no actual adapter measurement, electrical-level validation, analog
pad model, edge jitter, metastability, variable synchronizer latency or SDF.
The one-word repair is ordinary firmware engineering. The experiment supplies
no automatic synthesis, all-program exclusion, novelty proof or selection
guarantee. The earlier [SPI capability demonstration](../capability/README.md)
retains its distinct, conditional no-program result.
