# Timeout certificates against the core RTL

This small experiment checks the opt-in firmware timeout analyzer against
`src/flex_core.v`. It loads each program through `program_write`, performs a real
START after synchronous reset, and records public outputs on every clock. It
does not force the program counter, watchdog, instruction memory, or any other
internal state.

With Python 3, Icarus Verilog 11, and `vvp` available:

```sh
python3 experiments/firmware_timeout/run.py --output build/firmware-timeout-rtl-01
```

Use `--iverilog` and `--vvp` to select explicit binary paths. The output directory
must not exist. The run retains source copies and hashes, declared expectations,
tool versions, raw per-clock traces, certificates, and every failed observation.
`result.json` reports whether all declared comparisons passed. No network access,
physical hardware, or hosted build is required.

The 22 cases include stalled inputs, a paused host, delayed RESUME, RESUME on
the expiry edge, a long WAIT, watchdog renewal, disabled and missing watchdogs,
a branch around LIMIT, a high-address pin branch, and a finite counted loop.
Near-expiry reloads check the edge on which expiration wins over instruction
execution. Raw words and expected terminal clocks are declared independently
of the analyzer's control-flow calculations.

A practical pair uses the existing `spi_master_program(0x55, profile="flex-v3")`
generator with its default timing and watchdog. The unchanged 17-word program
sends one SPI byte, then pauses for the host. With no host reply it faults and
releases its three driven pins at clock 65539, within its certificate. Changing
only the LIMIT operand to zero makes the checker warn; the same SPI transaction
completes, but the program remains paused and driving beyond that deadline.
The observer independently decodes eight clocked MOSI bits in both runs, so an
early setup failure cannot substitute for exercising the generated program.

Two unchanged shipped programs check the intended distinction between a
bounded transaction and continuous service. Continuous UART correctly remains
uncertified. The 50-word ACK target can wait before the first request, so it
also has no whole-program START timeout certificate. A separate **modified
checkpoint fixture** replaces its word 0 with `JMP 11`, then runs the original
hold, LIMIT, and PAUSE instructions. Its observed release at clock 320003
includes the jump and hold prelude. This result belongs to the modified fixture;
it does not certify the original target's entire START path.

All runs use a continuing 20 MHz clock. The only host operation during execution
is the declared RESUME pulse; host PC/count writes are outside this experiment.
Finite observations of deliberately unbounded programs are controls, not a
proof that those programs run forever. These are functional RTL simulations
without SDF, electrical pad models, board measurements, or silicon measurements.
