# Digital pin-level verification

The default `make -C test` selects the 50 MHz top (`flex-quad-wide-v1`) and
runs six public-port cocotb cases from `test_flex_submission.py`,
`test_routing_submission.py` and `test_buscraft_submission.py` at a 20 ns
project-clock period. They check high-address execution, independent engines,
stopped-clock reset, pin routes, output ownership and byte operations. The
same six cases are selected for functional routed-netlist testing. The frozen
20 MHz release retains its original five-case results.

Install Python 3.11 or newer, Icarus Verilog and `make`, then create the
environment from the repository root before running the commands below:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r test/requirements.txt
```

## Which checks run on the final design?

The six default cases concentrate on engines 0 and 1. The [independent interpreter](build7_reference/README.md) compares all four engines, the [mailbox experiment](../examples/build7/mailbox/README.md) checks handoff timing, and the [host and word tests](../experiments/build7/README.md) cover the four-engine loader and SRAM interface.

```sh
python3 -B test/build7_reference/run.py
python3 -B -m examples.build7.mailbox.run --out build/mailbox
python3 -B -m examples.build7.mailbox.decode build/mailbox
```

The [formal checks](build7_properties/README.md) cover pad ownership and grant order. The [routed audit](../experiments/build7/timing_audit/README.md) identifies the HX711 timing endpoints.

## Software smoke checks

Use the virtual environment above from the repository root.

```sh
.venv/bin/python -m pytest -q test/test_uart_program.py test/test_protocol_program.py test/test_physical_reports.py
PATH="$PWD/.venv/bin:$PATH" make -C test
```

## Retained test profiles

The filename `current_core_mutations.json` dates to the two-engine design. It and `rtl_mutations.json` are archived test inputs. The [historical index](../docs/archive/README.md) distinguishes those suites from the current tests. The test recipes below retain their original scope.

For the integrated identity/readback circuit, add the stopped-image/validity
test and the five boundary cases explicitly:

```sh
PATH="$PWD/.venv/bin:$PATH" make -C test \
  HARDWARE_PROFILE=flex-v3 COCOTB_TEST_MODULES=test_flex_submission,test_routing_submission,test_buscraft_submission,test_identity_submission,test_flex_boundaries
```

This selects 12 cases. Use the same module list for the separately prepared
gate run. The original qualification packet keeps its unchanged 11-case suite;
the added identity smoke test has its own source and execution receipt.

The independent interpreter and protocol-peer suites below use the historical
single-engine `legacy-v1` top. They are separate evidence, not an interpreter
comparison of the earlier two-engine circuit. The frozen two-engine core has a
[bounded one-step replay](../docs/archive/notes/core-transition-replay.md) that deliberately
constructs internal states, rather than using only public pins. That earlier
byte-operation circuit has separate [core and application checks](../docs/archive/notes/byte-operations-and-40mhz-applications.md).

For the historical single-engine EEPROM, SPI and UART demonstrations, the
[reviewer package](../demo/reviewer/README.md) supplies a pinned container
runtime and needs no host Python or CAD setup. The native instructions below
run the broader development tests.

The [complete software release regression](../docs/release-regression.md) also
requires Python 3.11+, the original engineering history and its documented fixtures. This submission snapshot includes the current native tests and selected evidence. The linked historical regression instructions describe the original checkout. Its source
hashing uses `hashlib.file_digest`. It includes the standalone sensor-service
adapter RTL check; cocotb suites, Linux and physical design remain separate.

For the locally downloaded OSS CAD Suite, invoke its `libexec/vvp` directly.
Its `bin/vvp` wrapper overrides `PYTHONHOME`, which conflicts with this venv:

```sh
PATH="$PWD/.venv/bin:$PATH" make -C test \
  ICARUS_BIN_DIR="$PWD/build/tools/oss-cad-suite/libexec" \
  CMD="$PWD/build/tools/oss-cad-suite/bin/iverilog"
```

Gate-level testing uses `GATES=yes`, `test/gate_level_netlist.v`, and the CMOS5L
standard-cell and I/O Verilog models beneath `PDK_ROOT`. Run `make -C test clean`
before switching between RTL and gate-level builds. The official Tiny Tapeout
workflow provides the netlist and models. IHP's unpowered `nl` netlist does not
have top-level power pins.

## Historical single-engine core and loader

Select these suites explicitly with `make -C test HARDWARE_PROFILE=legacy-v1`.
They compile `src/project.v` and `src/programmable_output.v`, not the current
`src/flex_*.v` circuit. The [eight mutation checks](../docs/archive/notes/mutation-verification.md)
also bind this historical profile.

`test_programmable_output.py` checks instructions and host commands against an
independent interpreter. UART transmission also has a separate waveform checker,
including all 256 bytes at the minimum three-clock bit period, long waits and
consecutive frames. The generator now fits six frames because bidirectional
pin setup consumes an additional instruction.

The suite covers reserved operands, invalid program fetches, address exhaustion,
staged writes, rejected-command acknowledgments, sticky errors, reset/disable,
STOP priority and recovery. Input instructions, pin directions, receive readback,
PAUSE/RESUME, host register updates and watchdog expiration extend the original
output-only baseline. Tests resolve the driven pad levels and feed those levels
back through `uio_in`, including external pull-ups and peer drives.

## Historical single-engine protocol peers

`test_protocol_io.py` checks:

- UART start/data/stop framing, received bytes and a rejected low stop bit.
- Mode-0 SPI full duplex and a target that returns the received command under
  independently varied SCLK phases.
- I2C write/read, address and data NACKs, open-drain drive, read-ending NACK and
  clock stretching.
- An I2C byte-boundary hold preserved across host calls and SWD inspection,
  followed by release and completion of the remaining ACK/STOP sequence.
- SWD request bits, parity, ownership turnarounds, WAIT retry, posted AP reads
  and a declared debug target's halt/read/resume state.
- Stalled inspection and corrupt SWD read parity, including the distinction
  between releasing I2C and recovering an already halted controller.

The debug peer decodes wire edges. It has a small DP/AP0 register model and
immediate modeled halt/resume transitions, not a simulated processor. It assumes
the debug port is already in SWD mode. It cannot establish physical MCU behavior,
real halt latency or whether a target permits debug access while I2C is held.

## Current-top boundary supplement

`test_flex_boundaries.py` adds five directed cases, each exercised on both
engines: WAIT 4095, LIMIT 0, SKIPNE at word 127, an unwritten fetch and rejection
of a program-word write while paused. Only public ports are used. It is an
explicit supplement, so it does not alter the historical five-case result:

```sh
mkdir -p build/flex-boundaries-fresh
PATH="$PWD/.venv/bin:$PATH" make -C test HARDWARE_PROFILE=flex-v3 \
  COCOTB_TEST_MODULES=test_flex_boundaries \
  SIM_BUILD="$PWD/build/flex-boundaries-fresh/sim_build" \
  COCOTB_RESULTS_FILE="$PWD/build/flex-boundaries-fresh/results.xml"
```

Create the output parent first and choose a new directory for each run. This
is finite RTL coverage, not a gate-level, full-ISA or timing proof.
The [October 27 receipt](../results/current_rtl_boundaries_20261027.json)
records five passing test entries and ten engine/scenario executions. It also
retains the initial WAIT fixture error and its correction. That historical
five-case RTL/gate result is unchanged; the current default adds the byte-operation
and clock case described above.

## Limits and physical checks

The current ASIC captures a stopped-clock reset pulse and requires two rising
release edges with REQ held at zero. Its default six-case suite includes
`stopped_clock_reset_invalidates_both_programs` and
`stopped_clock_reset_restores_default_routes`.

`python3 tools/check_reset_interface.py --output build/reset-interface-fresh`
instead compiles the historical single-engine `src/project.v` and
`src/programmable_output.v`. Its 24 reset scenarios and separate default-SDK
replay do not test the earlier two-engine top, despite the runner's retained
historical "production" label. It accepts `--iverilog` and `--vvp` paths.
The earlier `test/prehardware_reset` runner deliberately binds the historical
synchronous-reset top. Use the [qualification checkpoint](../results/reset_integration.json)
for that frozen baseline experiment rather than changing its source hashes.

The reusable program checker uses `test_program_timing.py` and
`test_program_timing_cli.py` for instruction semantics, phase partitions, strict
contracts, witness coverage and report semantics. `test_uart_timing_contract.py`
adds independent UART input scheduling and public host readback. Run
`python3 tools/check_timing_toolchain.py --output build/timing-toolchain-fresh.json`
for both protocol adapters and the
declared revision/peer-change benchmarks. See the
[toolchain contract](../docs/archive/notes/program-timing-toolchain.md) for coverage limits.

The [timed comparison](../results/timing_comparison.json) adds a direct UART RTL
baseline that loads once and restarts through public pins for each frame.
`test_timing_comparison.py` checks complete case coverage and evidence integrity;
`test_uart_timing_baseline_helpers.py` checks its independent phase construction
and contract requirements. `tools/check_timing_baseline_controls.py` checks
previously measured passing and failing programs. Those control runs are
separate from the three repetitions in `tools/check_timing_comparison.py`.

The separate [SPI timing-contract experiment](../docs/archive/notes/spi-timing-contract.md)
runs with
`python3 tools/check_spi_timing.py --output build/spi-timing-fresh.json`.
It compares a bounded executable
model with independently measured RTL pins, including cases where correct bytes
have inadequate setup time. Its tighter workload does not change the existing
SPI generator's documented minimum phase width. Its default is the historical
single-engine `legacy-v1` circuit; `--hardware-profile flex-v2` selects the
earlier fixed-bank two-engine circuit. This runner does not support the current
pin-routed top. Use the [current SPI recovery experiment](../experiments/spi_recovery/README.md)
for current-top results. The explicit output paths above keep reruns out of
tracked `results/` files.

The tests assume the specified bundled-data hold timing. They do not simulate
metastability, measure pad delay, prove timing closure or replace exhaustive
formal verification. A passing gate-level run without delay annotation checks
mapped digital behavior, not the claimed operating frequency. Input synchronization
adds latency, so firmware clock limits must be respected.

After physical design, `python3 tools/check_physical_reports.py runs/wokwi`
checks final setup, hold, fanout, slew, capacitance and filtered parasitic
annotation counts at every configured timing corner, plus aggregate routing,
Magic DRC, LVS and antenna counts. Missing metrics fail the check. This extra
gate catches constraints that the pinned flow's default checkers can leave as
warnings. It does not replace path-coverage review or the submission precheck.

Executed results and source identity belong in the
[current release guide](../docs/current-release.md). The
[earlier revalidation record](../docs/archive/notes/revalidation-2026-10.md) retains its
original source and results.
