# JTAG startup and host-result checks

The original JTAG example started its synthetic target in Test-Logic-Reset.
This experiment starts that target in each of its 16 TAP states, with dirty
instruction and shift registers, while the other engine transmits UART.
The host must reset the target, read IDCODE, select BYPASS, read its shifted
data and stop without leaving its outputs enabled. The existing 34-word
firmware and frozen production RTL are unchanged.

`plan.json` declares 32 positive sessions, one per state and engine, and two
negative controls. A control starts in Shift-IR and supplies only four reset
clocks. It must return the wrong IDCODE to the host. A clock-count rejection
alone does not qualify that control.

Review after the first passing run also found a gap in the inherited checker:
it collected host results by tag and could miss duplicates or reordered
records. `addendum.json` records that finding before the strengthened run.
The new audit requires exactly seven result records in order, in addition
to the existing pin, scan, pause, UART and output-release checks. The original
checker and its evidence remain unchanged.

## Run

Use Python 3.11 or newer and Icarus Verilog with SystemVerilog support.
The tested tool versions and binary hashes are retained with each run.
Supply absolute executable paths and a new output directory:

```sh
python3 -B experiments/application_jtag_paths/run.py \
  --iverilog /absolute/path/to/iverilog \
  --vvp /absolute/path/to/vvp \
  --output build/jtag-startup-new
python3 -B experiments/application_jtag_paths/check_evidence.py \
  --run build/jtag-startup-new
```

The runner records the source snapshot, generated firmware, commands, tool
identities, simulation logs, pin observations and host readback. A saved-source
repeat can invoke the copied `source/experiments/application_jtag_paths/run.py`
with a second fresh output directory. It recompiles and executes all cases.

To check the committed observations without running RTL:

```sh
python3 -B experiments/application_jtag_paths/check_evidence.py
python3 -m pytest -q test/test_application_jtag_paths.py
```

The tests alter retained host records to check that duplicate results,
reordered results and incorrect IDCODE bytes are rejected. The archive also
retains an early fixture compile failure and the first run under the original
acceptance rules. Neither is relabelled as the strengthened final run.

## Scope

This is one synthetic target with all 16 initial TAP states and fixed seeded
register contents. It checks the public-loader host workflow and concurrent
UART in RTL simulation. It does not test a commercial device, a Linux JTAG
stack, a scan chain, SDF delays, electrical loading or physical hardware.
