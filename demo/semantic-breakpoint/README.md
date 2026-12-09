# Two interpretations, one transaction

This bounded experiment lets two hypothetical byte-register models follow the
same controller write. One applies the write immediately; the other waits for
an observed I2C STOP. At their first conflicting read reply, the existing
programmable core holds SCL low while a scripted host callback chooses a model.
The controller completes the same transaction without reset.

The HTML viewer displays separate **recorded RTL runs**. Its controls do not
operate a chip, run another simulation, or demonstrate human-speed selection.
It is a self-contained HTML file with CSS controls, no JavaScript, no remote
assets and no network dependencies. Its report and trace links refer to local
evidence alongside the page. Modern browsers support the CSS selection controls;
older browsers show all cases.

## Reproduce locally

Use Python 3.9 or newer, cocotb 2.0.1, Icarus Verilog (`iverilog` and `vvp`),
and `make`. Install the Python dependencies in a local virtual environment:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r test/requirements.txt
```

The runner uses a compatible local OSS CAD Suite at
`build/tools/oss-cad-suite/` when present; otherwise Icarus Verilog must be on
`PATH`. No board, remote compute or SSH is involved. The recorded first run
used Python 3.9.6 and cocotb 2.0.1; its report records the compiler digest.

From the repository root, with the experiment inputs committed:

```sh
.venv/bin/python tools/check_semantic_breakpoint.py --output build/semantic-breakpoint-new
.venv/bin/python demo/semantic-breakpoint/build_page.py --report build/semantic-breakpoint-new/report.json --output build/semantic-breakpoint-new/index.html
```

Choose a **new output directory for each experiment run**. The runner refuses
existing directories and checks that its declared inputs match committed
source. Unrelated working files do not become experiment inputs. A failed run
is preserved; do not overwrite it or treat an incomplete report as a result.

To view an already completed run, use only the second command with that run's
report and a new HTML filename. The generator refuses existing output files.
It requires a passed report with all 28 distinct planned cases, successful
source/XML/matrix checks, the expected control outcomes, and matching hashes
for every linked case trace. It also checks the displayed choice timing,
decoded transaction, and fixed-personality comparison before writing the page.
The checks bind the viewer to its supplied report; they do not independently
re-prove the simulator result or guarantee files remain unchanged afterward.

For the first preserved run, the viewer command is:

```sh
.venv/bin/python demo/semantic-breakpoint/build_page.py --report build/semantic-breakpoint-run-01/report.json --output build/semantic-breakpoint-run-01/index.html
```

## What the viewer shows

The repeated-START selector covers two initial/write value polarities, two
model selections, and extra decision delays of 0, 128 or 4,096 core clocks.
At 20 MHz these are 0, 6.4 and 204.8 microseconds of additional scripted wait,
with ordinary host command time separate. The STOP-before-read control has no
reply disagreement and shows only its recorded immediate-model selection and
zero extra delay.

Each card includes both proposals, the chosen reply, actual selection and
first-sampled-bit cycles from the trace, decoded bytes and ACKs, and its
ordinary fixed-personality counterpart. The paired model implementation and
the separate conventional callbacks share the byte-register models and public
wire frontend. Matching outputs establish the bounded workflow rather than
new bug-finding power or a need for special silicon.

The primary matrix contains 22 completed sessions. Six controls cover late
switch refusals, no-choice watchdog expiry, host STOP before launch, reset
during the hold, and deliberate early-response rejection. The three aborts
are not successful replies and do not establish rollback or controller
recovery. The HTML report link exposes all 28 cases; controls are not offered
as successful selectable reply paths.

The production RTL is unchanged. The result concerns constructed device
semantics and ideal digital simulation, without SDF, analog pads, jitter,
metastability or physical-device measurements. It establishes neither a new
differential method nor originality, performance superiority or competition
selection. See the [fixed plan](../../docs/archive/plans/semantic-breakpoint-plan.md) and
[source audit](../../docs/semantic-breakpoint-prior-art.md) for scope.
