# EEPROM Pico preparation

These eight RP2040 UF2 images prepare a bounded FPGA/MCU smoke fixture. They
have not run on boards. The separate [preparation plan](../../docs/archive/peripherals/eeprom-pico-preparation-plan.md)
defines the digital checks and failure controls before measurement. The ASIC,
58-word EEPROM program and earlier demonstration results are unchanged.

| Image stem | Role |
| --- | --- |
| `eeprom_host_instant` / `eeprom_host_busy` | Compare two C models; hold the first conflicting reply for 200 us, select the prearmed policy and continue |
| `eeprom_host_fixed_instant` / `eeprom_host_fixed_busy` | Ordinary single-model baselines, without the comparison hold |
| `eeprom_host_stale` | Delay the busy choice for 2,500 us; expect stale-choice rejection and reset |
| `eeprom_controller_0` / `eeprom_controller_1` | Hardware-I2C one-byte write/random-read; no retry or one declared 5 ms retry |
| `eeprom_recorder` | Passive finite 20 Msps SDA/SCL capture, exported after sampling |

The host takes observed bytes from the ASIC's public RX interface and START/STOP
times from captured edges. Knowing the bounded request shape selects routines;
it does not supply the model's observations. Model authorization is checked
again immediately before RESUME. All paths have a 10 ms software deadline and
the unchanged ASIC watchdog remains 13.1072 ms at nominal 20 MHz. A stopped host
cannot renew it. The timed model commits 2 ms after observed programming STOP.

This fixture declares a 100 us gap after the programming write and a provisional
4,000-cycle/200 us launch guard. The reference Python model and its separate C
differential tests retain their original 256-cycle guard. Neither guard is a
measured RP2040 worst-case guarantee. FIFO/DMA latency, CPU service, GPIO timing
and separate oscillator errors still need physical measurements.

The smoke controller is purpose-written SDK code. It does not execute the
historical Zephyr helper bodies or reproduce their timeout defect. Those remain
a later stage; the existing source-backed native demonstration remains the
competition evidence. See [controller behavior](CONTROLLER.md),
[capture contract](CAPTURE.md) and the [hardware plan](../../docs/archive/notes/eeprom-hardware-plan.md).

## Reproduce locally

Use a full repository checkout and fresh output directories. The runners refuse
to overwrite evidence. `build.py` and the default `run_rtl.py` require all their
source inputs to match HEAD; the latter's explicit `--preparation` mode labels
uncommitted exploratory work. Commit a local implementation change before
recording a final run. No command below opens USB devices or programs a board.

```sh
.venv/bin/python demo/eeprom-pico/test_session.py --output build/eeprom-pico-session-new
.venv/bin/python demo/eeprom-pico/test_capture.py --output build/eeprom-pico-capture-new
.venv/bin/python demo/eeprom-pico/run_rtl.py --output build/eeprom-pico-rtl-new
.venv/bin/python demo/eeprom-pico/build.py --output build/eeprom-pico-build-new
```

The first two need Python 3.9+ and a native C11 compiler for the model test.
The RTL runner additionally uses cocotb 2.0.1, make and the existing pinned
OSS CAD Suite 20260919 at `build/tools/oss-cad-suite`; native `libexec/vvp`
executes cocotb. The recorded Mac run uses Apple clang 17 and Python 3.9.13.
The cross-build needs CMake 3.30.5 at `.venv/bin/cmake`, Arm GNU 14.3.Rel1,
Pico SDK `079c6f39023649b154152db30f1d781e884879bc` and TinyUSB
`86ad6e56c1700e85f1c5678607a762cfe3aa2f47` from
[`demo/setup_tools.py`](../setup_tools.py). It reads their installed paths from
`build/tools/demo-tools.json`; this machine uses `build/tools/pico-sdk-pioasm`.
Use `--tools-record`, `--cmake` and `--picotool-dir` for other local paths.

A prebuilt native picotool CMake package is required, defaulting to
`build/demo-host/_deps/picotool`, produced by the earlier Pico host build from
picotool commit `2041936441b48a3cc53ae3da9e805229fe8f4e18`. CMake's download
fallback is disabled. The build records the native executable hash. Populate
these prerequisites before running; this is an offline build on a prepared
host, not a new one-command clean-machine installer. The existing project
[reviewer package](../reviewer/README.md) remains the clean-clone simulation route.

`package_notices.py` requires the existing hash-verified cache at
`build/tools/firmware-notice-sources`. The existing
[notice setup/packager](../package_firmware_notices.py) documents its public
upstream inputs. The new collector does not download. Missing or corrupt input
is a failure, not permission to publish binaries without attribution. Keep the
complete generated `notices/` beside distributed ELF/BIN/UF2 files. It covers
project, SDK, TinyUSB, pico_printf, Newlib and GCC runtime terms; conservative
Newlib source candidates do not reconstruct Arm's exact vendor build recipe.

## Later physical operation

First finish board-revision inspection, the connector drawing, a binary USB
collector and a reviewed clock/trigger/DONE measurement procedure. The current
recorder uses GP2 only to start capture and samples only SDA/SCL; it cannot yet
measure the FPGA's 1 MHz diagnostic probe or the DONE edge. Configured clock
metadata is not calibration. Do not interpret a valid CRC as physical success.

Once those preparation gaps are closed, the logical sequence is: hold the FPGA
in reset, power and inspect the fixture, open all three serial ports, send `a`
to the recorder and controller, wait for their `ARMED`/`READY` responses, then
send `a` to the host. Each image runs once and needs reset before another case.
The host/controller disable interrupts while armed; USB can pause. The passive
recorder permits background USB interrupts and rejects reported capture loss.
The controller's DONE means finished, including failures.

Preserve the recorder's complete binary serial stream without terminal newline
conversion, plus the separate host/controller output. Decode a saved stream:

```sh
.venv/bin/python demo/eeprom-pico/decode_capture.py --input capture.bin --output decoded-case
```

The decoder verifies framing, length, CRC, completeness, loss and clock metadata
before decoding actual sampled bits into START/STOP, bytes and ACKs. Synthetic
acceptance/rejection fixtures test that process; they are not captured bus data.
Reject overflow, partial USB exports, stale authorization, unexpected shape or
mismatching independent observations. A host `transport_ok` alone is insufficient.

The useful next physical result is interoperability: the real controller and
unchanged FPGA exchange bytes while the model disagreement and bounded choice
are observable. This code adds preparation evidence, not a novelty claim or a
prediction about the competition outcome.
