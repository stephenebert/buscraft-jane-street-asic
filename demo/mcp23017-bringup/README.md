# MCP23017 interrupt effect bench preparation

This directory prepares three Pico H boards for the separate
[ULX3S MCP profile](../../fpga/ulx3s-mcp/README.md). The FPGA runs the unchanged
programmable ASIC. The host supplies register values and selects read effects.
The controller runs extracted historical Linux debugfs and IRQ functions through
a Pico I2C transport. The passive recorder observes bus, IRQ and policy pins.
It is a bounded driver port, not a Linux kernel or complete MCP23017 model.

No board has been purchased, programmed or measured. Native C/RTL tests,
cross-compilation and FPGA routing have distinct scopes. Read the
[fixed acceptance plan](../../docs/archive/peripherals/mcp23017-board-plan.md) and the
[preparation result](../../docs/archive/notes/mcp23017-board-review.md)
before treating files as ready for a physical trial.

## Reproduce locally

Use the repository's existing virtual environment, local OSS CAD Suite,
Arm GNU 14.3.Rel1, Pico SDK and verified Linux source cache. Commands refuse
existing output directories. They neither find USB devices nor program boards.

```sh
.venv/bin/python demo/mcp23017-bringup/build.py \
  --output build/mcp23017-pico-new
.venv/bin/python demo/mcp23017-bringup/test_wiring.py \
  --output build/mcp23017-wiring-new.json
.venv/bin/python -m unittest discover -s demo/mcp23017-bringup -p test_decoder.py
.venv/bin/python demo/mcp23017-bringup/run_rtl.py \
  --output build/mcp23017-board-host-new
.venv/bin/python demo/mcp23017-bringup/audit_rtl_capture.py \
  --experiment build/mcp23017-board-host-new \
  --output build/mcp23017-recorder-audit-new.json
```

These commands require every build input to match HEAD. Add `--preparation`
to the build or RTL runner for exploratory work; it records working-file
hashes without claiming committed inputs. Controller generation
verifies pinned original Linux sources and retains their complete originals,
GPL text, unchanged extracted functions, shims and a record of generated files.
The build emits ELF/BIN/UF2 files, link maps, size checks and notices. Keep the
complete notice directory with any shared firmware; the controllers include
GPL-2.0 code and the overall image is not Apache-only.

## Prepare a labeled case kit

After the Pico build and the separate FPGA profile build pass, package a case:

```sh
.venv/bin/python demo/mcp23017-bringup/prepare_case.py \
  --build-report build/mcp23017-pico-new/report.json \
  --fpga-result build/ulx3s-mcp-new/result.json \
  --case old_clear --output build/mcp23017-kits-new/old_clear
```

Use the actual fresh build paths. Each kit includes labeled `HOST-<case>.uf2`,
`CONTROLLER-<case>.uf2`, `RECORDER-mcp23017.uf2`, a separate
`CALIBRATION/HOST-PROBE-ISOLATED.uf2`, `MCPFPGA.bit`,
the complete notices, source snapshots, case definition and wiring. The tool
checks all declared firmware and FPGA artifact hashes, current source inputs
and case-to-build options. It refuses existing destinations. Its unfilled
flash receipt records what an operator later observes; hashes alone do not
prove which firmware is running on a connected board. Packaging does not
detect or program devices.

## Board roles and cases

[cases.json](cases.json) declares 14 intended trials. The old dump under faithful
clear semantics should lose the notification; the fixed range should preserve
one notification and let the handler clear IRQ. A preserving mock may deliver
one notification but leave IRQ pending. That is an inadequate model, not a fix.
Fixed-model controls have the same information and expected outcomes as their
paired counterparts. No diagnostic superiority is inferred.

| Role | Image choice |
| --- | --- |
| Host | `mcp_host_clear`, `preserve`, `fixed_clear`, `fixed_preserve`, `no_event`, `stale` or `stopped`, each with the `mcp_host_` prefix |
| Controller | `mcp_controller_old` or `fixed`; corresponding `old_no_dump`, `fixed_no_dump`, `old_no_event`, `fixed_no_event` controls |
| Recorder | `mcp_recorder` for every trial |
| Separate calibration | `mcp_host_probe`, never wired as the trial host while GP28 is attached to the FPGA clock probe |

The controller's 100 us gaps between transactions give the software host time
to rearm. Host-controlled framing and byte-boundary holds are debugger
instrumentation: the real MCP23017 does not stretch SCL. Once a byte launches,
its selected effect is fixed through the eighth falling SCL edge.
The physical policy wire is a per-byte clear-enable, not a permanent model ID.

## Wiring and power

[wiring.json](wiring.json) is the complete source-derived net list, including
both ULX3S header-number conventions and Pico physical pin numbers. The
checker rejects conflicting outputs, reserved/power contacts, incorrect
directions, missing pull resistors and an accidental clock/policy connection.
It cannot inspect actual mating orientation or continuity.

| New signal | FPGA | Pico connection |
| --- | --- | --- |
| IRQ, active low | GP19, F17; J2 female/angled16 or male/vertical15 | Controller GP6, physical9; recorder GP5, physical7 |
| Per-byte policy | GN19, G18; J2 female/angled15 or male/vertical16 | Host GP28, physical34; recorder GP6, physical9 |

Retain the existing loader/status/reset assignments. Host GP26/27 only observe
SDA/SCL. Recorder GP0..7 observe SDA, SCL, trigger, clock probe, DONE, IRQ,
policy and reset respectively. The new format deliberately rejects the old
recorder's request/ACK channel map. The host still checks loader handshakes,
but those two signals are not independently recorded by this eight-channel
recorder.

Use 4.7 kOhm SDA/SCL pull-ups and a 10 kOhm IRQ pull-up to the designated host
3.3 V supply; use 10 kOhm reset and policy pull-downs. Boards have their own USB
power and common ground. Do not join regulator outputs. Confirm selected FPGA
banks are 3.3 V. Keep the signal harness isolated during programming and power
changes; an FPGA power cycle restores its preexisting flash configuration.
The previous [inspection guide](../../docs/archive/peripherals/eeprom-wiring-guide.md) explains
the power/isolation procedure, but its EEPROM signal table is superseded by
this directory's net list for this application.

## Separate calibration mode

Power down and isolate the signal harness. Disconnect host GP28 from the policy
net. Only then connect GP28 to the FPGA clock probe and load `mcp_host_probe`.
The unchanged calibration image makes GP28 an input and emits the old
`eeprom-measurement-v1` host-probe format. Use the existing
[calibration collector](../eeprom-bringup/COLLECT.md) in probe mode. A relative
clock ratio is not an externally calibrated second.

Power down and isolate again before restoring GP28 to policy and loading a
trial host image. Remove the GP28-to-clock wire completely. The recorder's
own clock-probe input remains connected in trial mode. Never load trial host
firmware with GP28 still attached to the clock output.

## What a physical run must establish

After inspected wiring, firmware loading and separate calibration, collect
one declared case with all three explicit serial-port names:

```sh
.venv/bin/python demo/mcp23017-bringup/collect.py --case old_clear \
  --host-port /dev/cu.HOST --controller-port /dev/cu.CONTROLLER \
  --recorder-port /dev/cu.RECORDER --output build/mcp-physical-old-clear-01
.venv/bin/python demo/mcp23017-bringup/evaluate_trial.py \
  --input build/mcp-physical-old-clear-01 \
  --output build/mcp-physical-old-clear-01-functional.json
```

Replace those port placeholders with inspected device paths. The collector
queries firmware configuration, arms recorder then controller then host, and preserves
raw bytes even on failure. `collected` means complete framing/configuration.
The evaluator separately checks completed-workload bytes, effects and
notifications. It deliberately refuses to award a completed-workload verdict
to stale/stopped fault captures; inspect those against the abort/watchdog
conditions in the plan. Neither verdict certifies electrical timing.

The recorder has a finite 160 kB capture at nominal 10 MS/s for 16 ms. It uses
input-only PIO, completed DMA words and a loss-checked binary export. It cannot
prove analog rise times or distinguish all sub-sample timing differences. The
450 ns core result belongs to the 20 MHz digital simulation. Board acceptance
needs actual rail, bus-rise, policy setup and IRQ-delay measurements, and a
bounded host service/capture-age check. Keep every failed capture and repeat
each declared case in fresh output directories; do not replace failures with
successful reruns.

The input transition is injected into the host model before the trial; no
physical switch or sensor is involved. The stale case injects a second model
transition while a decision is held. This isolates decision freshness; it is
not proof of arbitrary asynchronous sensor handling.
