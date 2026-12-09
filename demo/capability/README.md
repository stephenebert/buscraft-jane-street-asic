# Firmware fix or chip limit?

This demonstration asks whether a specified SPI response deadline can be met
by changing firmware on the existing 20 MHz core. It combines supplied
programs, an independent public-pin RTL test, a separate instruction model,
and a bounded formal dependency check. The runner creates a results page
only after its required checks complete; this README is not a recorded result.

## Run locally

From the repository root:

```sh
.venv/bin/python demo/capability/run.py --output build/capability-new
```

Prerequisites are Python 3.9 or later and the local OSS CAD Suite tools
`iverilog`, `vvp`, `yosys`, `yosys-smtbmc`, and `yices-smt2` under
`build/tools/oss-cad-suite/bin/`. The suite must match the local operating
system/CPU and include its runtime files. The demonstration uses Python's
standard library and these tools; it does not require a GPU, SSH, a board,
or a remote compute service. After tool installation, execution is local.
Tool versions are retained in the child reports.

Choose a **new output directory inside this checkout** on every run.
Existing directories are refused. Source files and earlier evidence are
preserved. A completed run produces:

- `index.html`: the demonstration, viewable in a browser.
- `report.json`: aggregate outcome, source hashes, commands and artifact hashes.
- `programs.json`: the exact supplied instruction words.
- `model/` and `rtl/`: separate observations and reports for the main matrix.
- `positive/` and `shifted/`: controls for the independent transaction oracle.
- `proof/`: formal models, logs, a SAT witness and the exact claim/assumptions.

An aggregate exit of zero and `report.json` status `complete` are required.
A child RTL runner may exit zero while reporting deliberately failing
firmware: those failures are observations. Inspect the aggregate outcome.
On failure, retain the output directory and read its reports/logs before
trying a fresh directory. A timeout or tool error is not an impossibility
result.

## Fixed task and scope

The synthetic peer sends a complete mode-0 SPI command. The target must
return `80` for `A5`, otherwise `00`; preserve command readback; provide
50 ns setup and hold; drive only MISO; release strictly before CS rises;
and finish paused without a fault. The host loads the program through the
public interface and provides no assistance during the transaction.
These requirements are not a commercial device's specification.

The new question uses a **300 ns gap (G=6)** between the final command
sample and first response sample. Each supplied image is tested on
256 commands × four phases `{0,1,8,15}/16` of a core period × two CS
launch offsets `{32,47}` periods: **2,048 transactions per image**.
The standalone RTL bench and its waveform oracle do not import the
instruction model. The aggregate runner separately compares their recorded
waveforms and observations with the older model/generator.

The candidate is an ordinary, manually supplied one-word repair:
word 12 changes from `8006` (`WAIT SCLK high`) to `2009` (`WAIT 9`).
It exploits the declared prefix timing. **The tool does not synthesize
this repair**, and it is not a general guarantee for arbitrary SPI clocks.
Both previous schedules are retained as comparators.

The **150 ns gap (G=3)** is a separate formal question. Two copies of the
unchanged core share an arbitrary immutable 1,024-bit program and all 147
other initial state bits. The check attempts to exclude opposite actively
driven MISO answers through edge e2; a satisfiable e3 control is required.
The whole-task exclusion is conditional on its explicit embedding: A4/A5
share their prefix, disclose their final bit at L−T, and at a legal half-cycle
phase need stable opposite answers by L+2T. Their earliest distinguishing
output is at e3, L+2.5T. The arbitrary-state SAT control is not a reachable
complete SPI program. See `proof/report.json` and the
[earlier analysis](../../docs/spi-capability-review.md).

**G=4 and G=5 are not analyzed.** A passing G=6 matrix establishes neither
continuous phase coverage nor the minimum feasible gap. Simulation and SMT
use ideal digital timing, with no SDF, analog pad effects, jitter, variable
synchronizer latency or silicon measurements. Solver logs are not separately
checked proof certificates.

## Controls and ways this can fail

- Replace the repair's conditional output write with `WAIT 0`: the full
  transaction oracle must detect a failure.
- Shift the first response edge from G=6 to G=7 while retaining the G=6
  declaration: all eight A5 phase/offset cases must be rejected by the
  input-waveform audit.
- Run the unchanged early-comparison image at G=7: its full 2,048-case
  matrix must pass as a positive oracle control.
- Require both the e2 exclusion and the later e3 SAT control. A SAT answer
  at the excluded bound defeats that bound; unknown/error establishes neither.

One failing required transaction disproves the candidate's claimed G=6
coverage. An undetected mutation, malformed waveform or model/RTL discrepancy
invalidates the corresponding evidence. Even a successful run demonstrates
this bounded debugging workflow, not a new synthesis method, measured
developer-effort savings, originality by itself, or competition selection.
The [predeclared plan](../../docs/spi-g6-capability-plan.md) records the
question, ordinary repair and stopping criteria.
