# Can Linux see an input that has already returned low?

This experiment uses one Buscraft engine to recognize an I2C register read and
generate a finite input pulse. The other engine continuously transmits
`IRQ READY\r\n`. A complete Linux kernel, historical MCP23017 driver and GPIO
application run under QEMU, connected to the simulated chip and digital
peripheral model.

**All 20 Linux cases qualified and matched the predictions.** All 20 concurrent
UART traces matched their isolated references; **3,951 complete UART frames**
decoded correctly. The [results](../../results/short_pulse_linux.json) and
[restoration receipt](../../results/short_pulse_linux_verification.json) bind
the retained evidence. The original engineering release remains unchanged.

The practical question is whether a latched interrupt becomes an application
event when the input returns low before the driver reads its current level.
The [pre-execution predictions](prediction-notes.md) explain why interrupt
capture and application delivery can disagree. This is a reusable timing
regression on the existing circuit; the experiment does not modify Linux or
repair its handling of short pulses.

## What happened

The numbers below are rising-event notifications received by the application.
Each cell is a separate Linux boot, with its own concurrent UART reference.

| Input | Old, 10 us delay | Repaired, 10 us | Old, 1300 us | Repaired, 1300 us |
| --- | ---: | ---: | ---: | ---: |
| 50 us pulse | 0 | 0 | 0 | 0 |
| 1200 us pulse | 0 | 0 | 0 | 0 |
| 2000 us pulse | 0 | 1 | 1 | 1 |
| Persistent rise | 0 | 1 | 1 | 1 |
| No event | 0 | 0 | 0 | 0 |

Every finite pulse had the requested high duration, every final pending IRQ
cleared, and every ordinary GPIO read completed. UART output values, output
enables and transition times matched over the full observation intervals.
Partial final UART frames were retained separately from the complete-frame
count.

For example, in the repaired driver's early 1200 us case, INTCAPA remembered
high, but the input fell before the later GPIO read. The driver requires that
later GPIO value to be high before dispatching a rising event, so the
application received none. Both historical repairs can work as intended
without guaranteeing delivery of this short pulse.

This is useful when testing software that expects a peripheral's interrupt
capture to preserve a brief input. The same circuit can generate repeatable
input timing at a transaction boundary while another protocol keeps running.
The example distinguishes a remembered peripheral input from an application
notification, using the complete driver and real kernel interrupt handling.

## Declared experiment

The [plan](plan.json) fixes twenty fresh Linux boots:

- Two pinned driver versions: the historical original and the version with
  both earlier interrupt-race repairs.
- Two delays after the first INTFA read-address ACK: 10 and 1300 microseconds.
- Three pulse widths: 50, 1200 and 2000 microseconds, plus persistent-input
  and no-event controls at each position.

All timings use a 20 MHz core clock. The guest supplies 1000 explicit idle
queries, advancing a total of 5 ms after the initial interrupt service.
Register transfers advance additional time. This covers every programmed
falling edge. Ordinary GPIO reads and userspace event delivery go through
the actual kernel interfaces.

Engine 1 maps SDA/SCL/event/IRQ to UIO6/4/1/7, with only the event pin writable.
Engine 0 maps its logical pins to UIO3/0/2/5 and drives UART only on UIO3.
The fixture releases old output reservations, commits and reads back both
routes, loads both programs and starts UART before the trigger. No host
loader command supplies either edge after arming.

The pulse images occupy 53–71 of 128 words; UART occupies 101. The largest
pulse program leaves 57 words free, and the peer engine has 27 remaining.
These are measured image sizes, not a lower bound on what another program
could achieve with fewer instructions.

## How results are checked

The independent auditor decodes the public loader and I2C wires, verifies both
input edges, reconstructs capture and read-clear behavior, and reconciles the
wire traffic with the Linux transport and application logs. It also decodes
UART and compares the complete output-latch/output-enable trace with an
isolated execution of the same UART program over the same number of core
clocks. Only the public START origin is aligned; intervals are not removed.

Predictions and qualification are separate. A correctly generated pulse with
an unexpected application result is a retained prediction discrepancy.
Missing edges, wrong binaries or incomplete observations are fixture failures.
Corruption controls check that the auditor rejects altered evidence.

The retained controls reject **31 altered-evidence cases** and accept three
positive controls, including a valid disagreement with a prediction. Two
observer issues were corrected after execution began: START acknowledgement
can precede the program's initial DIR instruction, and two console lines had
the known kernel message `random: fast init done` appended to complete JSON.
The correction requires output enable within two core clocks plus the
recorder's 2 ps settling allowance, then continuously through both pulse edges
and completion. The parser splits only that exact suffix and preserves JSON
bytes. Unknown suffixes, altered JSON and output-enable drops still fail.

The original failed audit, exact corrections and unchanged raw logs are in
the evidence archive. The DUT, programs, frozen predictions and observations
were not changed or rerun to obtain qualification. Subsequent reproductions
include the corrected observer in their pre-execution source freeze.

## Scope

The peripheral is an ideal digital MCP23017 model. Whole-byte snapshots and
read-clear instants are explicit model assumptions. The tested widths do not
establish a real device's minimum detectable pulse, electrical behavior or
sampling aperture. Linux CPU and IPC waiting do not advance simulation time;
the declared bus operations and idle queries do. This is not a calibrated
real-time Linux scheduler.

The driver revisions are pinned historical sources. A result here is not a
diagnosis of current Linux, a newly discovered upstream bug or a demonstrated
advantage over other instruments. This supplement uses RTL simulation and
adds no SDF simulation or silicon measurements. The frozen source and release
archive remain the baseline; earlier SPI and Linux evidence remains intact.

## Reproduce or inspect the evidence

To restore the source/observations packet and independently re-audit all
twenty public-wire cases and UART pairs, using Python 3.9 or newer:

```sh
python3 -B tools/short_pulse_evidence.py verify
```

This does not rerun Linux or the simulator. The packet excludes kernel images,
modules, executables, rootfs/initramfs and compiled simulator products. Their
identities and the successful full local boot-binary audit are retained;
restoration cannot recheck omitted binary bytes.

For a new simulation, first obtain the
[provenance-bound Linux dependencies](../race_window/README.md#obtain-fresh-dependencies-instead).
Supply the immutable runtime image ID, kernel build volume, complete artifact
directory and accepted consolidated completion receipt:

```sh
bash experiments/short_pulse_linux/reproduce.sh \
  --runtime-image sha256:YOUR_IMMUTABLE_LINUX_RUNTIME_ID \
  --kernel-volume YOUR_KERNEL_BUILD_VOLUME \
  --artifacts /absolute/path/to/linux-integration-01 \
  --dependency-binding /absolute/path/to/consolidated-release/completion.json \
  --output build/short-pulse-new --jobs 2
```

The runner refuses an existing output directory and retains failures. It
checks kernel dependency provenance, builds the experiment guest and unchanged
kernel fixture, freezes the sources and programs, then executes all twenty
boots, original/corrected audits and evidence controls. `--prepare-only` stops
after dependency checks, compilation and freezing; it performs no DUT run.

The retained experiment reused the accepted runtime, kernel, driver modules
and byte-identical kernel fixture, and compiled the extended guest afresh.
It was not a fresh kernel or container build. Execution began from repository
parent `77a9b51` plus the new experiment files; the 89-file source snapshot
records the exact executed inputs. The archive also retains the local launch
commands. Firmware, circuit and source identities are checked independently
of documentation edits made after execution.

## Check another timing requirement

The reusable workflow changes a small JSON recipe; it does not require editing
firmware, kernel code or the testbench. Each entry requests one Linux boot,
one concurrent UART execution and one isolated UART reference. The original
20-case plan and evidence stay unchanged.

Create a single requirement using the command line:

```sh
python3 -B -m experiments.short_pulse_linux.recipe create \
  --id my-pulse --driver complete_fix --delay-us 10 --width-us 1800 \
  --expect-notifications 1 --output build/my-pulse-recipe.json
```

Or copy [the three-case example](example_recipe.json) and edit its `cases`
list. Set `driver` to `old` or `complete_fix`, and `mode` to `pulse`,
`persistent` or `none`. A pulse requires `width_us`; the other modes omit it.
Delay and width must each be **0.05–2000 us in exact 0.05 us steps**. A recipe
contains 1–20 uniquely named cases. Larger or different experiments require
an explicit fixture change; the runner rejects unsupported inputs.

Each case must choose exactly one result policy:

- `"expected_notifications": 1` declares a requirement before execution.
  Zero is also a valid requirement. A mismatch is retained and returns exit
  code **2**, even when pulse generation and UART qualification succeed.
- `"observed_only": true` records what happened without claiming that the
  notification count passed a requirement. It cannot be combined with an
  expected count.

The example deliberately asks the repaired driver to deliver a **1500 us**
pulse. The source and current digital model predict that this requirement
will fail: the later GPIO read should occur after the input falls. Its
**1800 us** case requests one notification and is predicted to pass. The old
driver's delayed 1800 us case is explicitly observed-only. This is a planned
acceptance-check demonstration, not a claim of an unexpected new Linux bug.
The recipe freezes the requested counts, not the measurements.

Validate a recipe without compiling or running the simulator:

```sh
python3 -B -m experiments.short_pulse_linux.recipe validate build/my-pulse-recipe.json
python3 -B -m unittest experiments.short_pulse_linux.test_recipe
```

Then supply the same provenance-bound dependencies described above:

```sh
bash experiments/short_pulse_linux/reproduce_recipe.sh \
  --recipe build/my-pulse-recipe.json \
  --runtime-image sha256:YOUR_IMMUTABLE_LINUX_RUNTIME_ID \
  --kernel-volume YOUR_KERNEL_BUILD_VOLUME \
  --artifacts /absolute/path/to/linux-integration-01 \
  --dependency-binding /absolute/path/to/consolidated-release/completion.json \
  --output build/my-pulse-run --jobs 2
```

`--prepare-only` checks dependencies, rebuilds the unchanged fixture and
experiment guest, and freezes inputs without running the DUT. A normal run
also writes `report.md`, `audit.json`, controls and all raw observations. The
report separates pulse/device/UART qualification from expected notification
counts, and shows whether the ordinary GPIO read completed and the IRQ
cleared. A failed requirement is not hidden behind a successful qualification
label. Exit **1** denotes a qualification or execution problem, **2** a valid
measurement that disagrees with a declared requirement, and **0** qualified
evidence with no unmet declared requirement. An observed-only case remains
observed-only even when the overall command exits zero.

The output directory must be new. The runner freezes recipe bytes, expanded
plan, both firmware images, sources and binary identities before execution,
then rechecks them. Source and dependency mounts are read-only; the dedicated
output mount is writable. Invalid recipes, changed frozen inputs and
corrupted observations are rejected. Earlier raw data and the original
observer corrections remain intact.

**Fixed scope:** this is a configurable test of the retained MCP23017 fixture,
not a general device-description language. `delay_us` starts at the first
INTFA read-address ACK and includes up to 2 us of trigger recognition latency;
the requested pulse width is exact in core clocks. The clock, bus speed,
GPIO configuration, historical driver revisions and UART payload remain
fixed. The 5 ms idle-query interval covers all supported falling edges.
Testing another register boundary, driver or peripheral requires adapting
and reviewing the fixture. The digital-model and RTL-only limitations above
apply unchanged.
