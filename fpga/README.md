# FPGA designs

For the submitted 50 MHz chip, use the [four-engine wrapper and simulation](build7/README.md). No board measurements were made.

## Earlier 20 MHz wrapper

`protocol_fpga.v` wraps the original single-engine RTL. Each of the four protocol pins
has its own top-level tristate driver, and the input synchronizer reads the
resolved physical pad. Releasing an I2C line therefore allows another device to
hold it low. The wrapper supplies no pullups, clock generator or board pin map.

| Port | Direction | Connection |
| --- | --- | --- |
| `clk20` | Input | Continuous 20 MHz core clock |
| `reset_n` | Input | Active-low reset |
| `enable` | Input | High to run; low immediately releases protocol outputs |
| `loader_data[7:0]` | Input | Bundled command data |
| `loader_command[1:0]` | Input | Address, low byte, high byte, or control command |
| `loader_request` | Input | Host request toggle |
| `loader_acknowledge` | Output | Accepted or rejected request toggle |
| `status[7:0]` | Output | ASIC `uo_out`: loader error, fault, event, running, readback nibble |
| `protocol[3:0]` | Bidirectional | Protocol P0 through P3, corresponding to ASIC `uio[7:4]` |

See the [original loader and instruction set](../docs/archive/notes/programmable-io.md). Hold the command and data
stable for at least one core clock before toggling request, then keep them stable
until acknowledge matches request. Start with request low while reset is active.
Reset or disable also forces acknowledge and status to zero. Acknowledgment does
not imply that the command was legal; check the loader-error status bit.

## Reproduce the generic checks

From the repository root:

```sh
python3 fpga/check.py
```

The script uses the existing `build/tools/oss-cad-suite` installation when present,
or `iverilog`, `vvp` and `yosys` from `PATH`. Override them with `--iverilog`,
`--vvp` and `--yosys` if necessary. Logs, a generic synthesized netlist and a
source-hashed result go in `build/fpga-wrapper` by default. No downloads or board
tools are required.

The standalone Verilog testbench uses weak pullups and a separate open-drain peer.
All assertions observe only external pins, loader acknowledgments and status.
It checks all 16 external input patterns through firmware and host readback,
independent output enables, simultaneous peer-low resolution, complementary
push-pull patterns feeding back through the pads, a peer holding a line low after
the FPGA releases it, normal release, watchdog
release, and reset/disable release without a clock edge. Generic Yosys synthesis
must retain one tristate buffer at each of the four protocol pads and infer no
latches. These checks do not establish FPGA placement, routing or timing.

The generic synthesis script explicitly runs Yosys `tribuf` before synthesis so
the four pad tristates remain represented in the netlist. Keep the selected
board tool's equivalent I/O-buffer handling enabled.

## Adapt for a selected board

The following files are deliberately not supplied until the board is known:

1. A board top module that instantiates `protocol_fpga`, generates the 20 MHz clock
   from the actual oscillator, and controls reset. Keep reset asserted until the
   board clock is stable. If a board-specific I/O primitive is required, replace
   each wrapper tristate with that primitive and retain its pad input feedback.
2. A board constraint file with actual package pins, I/O voltages and the clock
   constraint. The base period is 50 ns. Constrain the real loader interface and
   clock-domain crossings using the selected FPGA tool's flow.
3. A project/build file for the chosen FPGA family, including
   `src/project.v`, `src/programmable_output.v`, `fpga/protocol_fpga.v` and the board
   top. Run the vendor or supported open-source place-and-route and timing checks.
4. A host adapter that presents the bundled loader signals, or a board-specific
   serial bridge if there are too few accessible pins. This direct interface needs
   27 signals including the clock; power and grounds are additional. The reset
   and enable inputs can be driven locally instead of from the host.

Use external pullups for open-drain buses and choose an electrically compatible
connection to the target. For I2C firmware, the output latch must stay zero while
the enable switches between driven-low and released. The wrapper does not add
level conversion or protect against push-pull contention.

A real transaction-breakpoint demonstration still requires an FPGA board, a
debug-enabled MCU target, an electrical connection plan, target firmware and an
observed halt/read/resume transaction. Simulation and generic synthesis are
preparation for that demonstration, not evidence that it has happened.
