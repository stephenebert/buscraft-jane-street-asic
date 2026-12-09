# EEPROM fixture: preparation before purchase

This layer finishes offline preparation around the existing ASIC and Pico
smoke fixture. It adds a binary collector, an eight-channel recorder, a host
clock probe image, a trace evaluator, a checked harness and labeled per-case
firmware bundles. It has not acquired physical board data. The
[plan](../../docs/archive/peripherals/eeprom-bringup-plan.md) fixes acceptance rules before tests;
the [wiring guide](../../docs/archive/peripherals/eeprom-wiring-guide.md) gives every connection.

There is one remaining purchasing dependency: a seller must confirm the exact
ULX3S revision, FPGA part and installed headers. The documented available stock
does not establish an assembled v3.1.7 board. Do not order an assumed match.
The guide includes the precise confirmation request and evidence behind it.
A different revision needs its own source audit/build before use.

## Build and check on this Mac

Use the existing prepared SDK/Arm/CMake/picotool tool paths described in the
[earlier Pico preparation](../eeprom-pico/README.md). This build performs no
network downloads or programming. For the local serial adapter tests and later
live collection, install only the pinned runtime in the project environment:

```sh
.venv/bin/python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes --no-deps -r demo/eeprom-bringup/requirements-serial.txt
.venv/bin/python demo/eeprom-bringup/run_checks.py --output build/eeprom-bringup-checks-new
.venv/bin/python demo/eeprom-bringup/build.py --output build/eeprom-bringup-build-new
```

The source inputs must match a committed revision and output directories must
be new. Tests exercise synthetic waveforms, scripted transports and locally
created pseudo-terminals; they do not enumerate or open USB hardware. The
pyserial wheel hash is from [PyPI's 3.5 release](https://pypi.org/project/pyserial/3.5/#files).
Its BSD terms remain installed with the dependency; this source package does
not vendor or relicense it. Other SDK/runtime notices accompany the firmware.

The eleven images are the eight previous target names rebuilt with the new
host/controller startup wrappers, plus `eeprom_host_stopped`,
`eeprom_measurement_recorder` and `eeprom_host_probe`. The older two-channel
`eeprom_recorder` is retained in this build for traceability; the bring-up
collector specifically requires the new measurement recorder. Never interchange
images merely because they enumerate as a USB serial port.

The C model, transport and 58-word program remain the earlier sources. New host
wrappers add a counted log end marker, a nonarming identity query and a separate
14 ms stopped-service control. The new controller wrapper changes only startup;
its bounded SDK transaction and cleanup bodies remain unchanged. These smoke
images still do not execute the historical Zephyr helper bodies.

## Make a reviewable case bundle

Choose one of the seven IDs in [cases.json](cases.json): `paired_instant`,
`paired_busy`, `fixed_instant`, `fixed_busy`, `busy_no_retry`, `stale_choice`,
`stopped_host`. This command only copies verified local files:

```sh
.venv/bin/python demo/eeprom-bringup/prepare_case.py --build-report build/eeprom-bringup-build-new/report.json --case paired_busy --output build/paired-busy-kit
```

It verifies build identities and complete notices, then supplies four labeled
UF2 files: host for the selected case, its controller, the recorder and the
separate host calibration image. Its manifest records each hash. The flash
receipt is an unfilled operator template; it does not assert anything has been
programmed. Preserve complete notices alongside the images.

## Later physical sequence

Perform the guide's board inspection, isolated SRAM loading, continuity and
rail checks before connecting a signal harness. Our reset input cannot control
unrelated stock FPGA flash firmware. Isolate signals before every FPGA power
cycle until our verified SRAM image is loaded. Disconnect/isolate the signal
harness before USB power removal or UF2 reprogramming; a powered FPGA must not
drive an unpowered Pico. The actual connector arrangement must make this
isolation practical before assembly. No software command substitutes for those
physical checks.

1. Label the boards HOST, CONTROLLER and RECORDER. Load only the matching,
   hash-checked images. Record actual device labels/ports and observations in
   the receipt. Record the FPGA image hash separately.
2. With host calibration firmware and the verified FPGA running, use the
   collector's `--probe-port` mode to save the host's relative clock trace.
   Calibration holds commands/request/trigger low and reasserts reset after
   its 1.6 ms acquisition. It never starts the ASIC program.
3. Isolate as required to replace the host calibration image with the selected
   trial image, then restore the inspected harness. Reset all three Picos
   before each trial. Use the same host board/explicit port as its probe record.
4. Collect one case. The collector opens only the three named paths, sends
   `?` once per role for identity, then arms recorder, controller and host in
   that order. A failed stage is preserved and never automatically retried.
5. Evaluate its saved independent trace against logs and the host probe record.
   Repeat the seven-case matrix ten times with separate directories, preserving
   every failure. Any unexplained mismatch stops acceptance.

Commands below are examples **for after assembly**. Replace the named paths
with the actual recorded `/dev/cu.*` ports; there is no automatic selection:

```sh
.venv/bin/python demo/eeprom-bringup/collect.py --probe-port /dev/cu.HOST --output captures/host-probe-01
.venv/bin/python demo/eeprom-bringup/collect.py --case paired_busy --host-port /dev/cu.HOST --controller-port /dev/cu.CONTROLLER --recorder-port /dev/cu.RECORDER --output captures/paired-busy-01
.venv/bin/python demo/eeprom-bringup/evaluate_trial.py --trial captures/paired-busy-01 --probe captures/host-probe-01 --output captures/paired-busy-01-evaluation.json
```

Optional `--artifact-manifest` and `--flash-receipt` collector arguments bind
those operator records. They do not cryptographically verify a running device.
After collection, retain `report.json`, all `.raw` streams and `measurement.json`.
The evaluator rechecks raw hashes and framing; keep failed files as evidence.
Detailed transport behavior is in [COLLECT.md](COLLECT.md); acquisition packing,
clock ratios and onset limits are in [measurement_CAPTURE.md](measurement_CAPTURE.md).

## What the verdict means

`collected` means transport/framing/configuration completed. It is insufficient
for case acceptance. `passed_trace_checks` means the finite observed bytes,
ACKs, relative clock ratios, response windows and completion behavior match the
predeclared case. The evaluator separately checks proposal/grant/launch ordering
and values, master NACK events, and fault paths that must not invent a read.
Synthetic tests retain a synthetic origin and never claim physical success.

The 1 MHz probe provides a relative time reference. Configured clocks do not
establish an externally calibrated second. A 5 us plus 0.1% timeline allowance
and the existing 200 us freshness guard remain declared acceptance assumptions
for physical validation. Actual launch delay includes capture age and CPU
service; 0.8 us packing alone does not bound FIFO/DMA latency. The recorder
waits for trigger high before sample zero and cannot reconstruct the rising
edge's missing prehistory. Analog rise time, metastability and worst-case
execution latency are not certified by digital traces.

A physical success would make the existing breakpoint demonstration stronger.
It would not independently establish universal originality or guarantee a
competition outcome. The later historical-driver port remains a separate stage.
