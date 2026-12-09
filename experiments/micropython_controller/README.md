# Controller runtime qualification

Run the deployed startup, loader, routing and continuous-clock modules under
Unix MicroPython or CPython, with Icarus driving the final 8×4 build-4 RTL.
Both clock profiles compile the same frozen core, loader and top from `src/`.
The auditor independently checks their hashes, the Makefile, the testbench
oscillator, and the observed clock edges.

At 20 MHz the fixture runs the [13 base cases](plan.json). At 40 MHz it adds
a [deadline case](clock-plan.json) in which the controller rejects a trial
before the hardware watchdog fires. The cases cover MAX31855 room/open
profiles with a concurrent BC UART, MCP events, a delayed host, stuck ACK,
route readback, ownership loss beside a running peer, timer wrap, invalid
images, JSON errors and transport-error shutdown.

Each modeled board operation advances simulation by 250 ns. Explicit waits
advance the free-running RTL clock. The client writes each completed case to
a separate host stream and releases temporary receipts between cases. This
keeps earlier cases off the MicroPython heap and adds no simulated pin time.
The host assembles the complete case list in `result.json`. The auditor checks
it against `cases.jsonl`, the final RPC and independently decoded public pins.

## Reproduce locally

Use Python with cocotb 2.x, Icarus Verilog and make. The original Linux
qualification used image
`sha256:98961383f16613376b697650e444095510b8b00dfe95179e8ab6a314991ebe8b`.
A regular Icarus installation can use `PATH`. For a split OSS CAD Suite
installation set `IVERILOG` to the compiler wrapper and `ICARUS_BIN_DIR`
to the directory containing the vvp executable for your Python environment.

Build the Unix standard VM from official MicroPython v1.26.1,
commit `647c8b96cae7e202c7a020395b7cfe65e5b8ce04`. In its source tree run

```sh
make -C ports/unix submodules
make -C mpy-cross -j4
make -C ports/unix -j4 MICROPY_PY_FFI=0
```

Set `vm` to the resulting executable and run the following in the Buscraft
repository root. Each simulation needs a fresh output directory. A complete
run produces several hundred megabytes of pin and RPC traces. The simulation
wall-time limit defaults to 1,800 seconds. Use `--timeout-seconds N` for a
different limit. A timeout stops the simulation processes and records a failed
execution receipt.

```sh
set -e
vm=/absolute/path/to/ports/unix/build-standard/micropython
cpy=$(command -v python)
for clock in supported-20mhz-v1 experimental-40mhz-v1; do
  prefix="build/controller-new-$clock"
  python -m experiments.micropython_controller.run --clock-profile "$clock" \
    --runtime "$cpy" --heap native --output "$prefix-cpython"
  python -m experiments.micropython_controller.audit "$prefix-cpython"
  for heap in 128K 256K; do
    python -m experiments.micropython_controller.run --clock-profile "$clock" \
      --runtime "$vm" --heap "$heap" --output "$prefix-$heap"
    python -m experiments.micropython_controller.audit "$prefix-$heap" \
      --micropython-binary "$vm"
    python -m experiments.micropython_controller.compare "$prefix-$heap" \
      "$prefix-cpython" --micropython-binary "$vm" --output "$prefix-$heap-comparison.json"
  done
done
```

For fresh builds the auditor hashes the independently supplied VM executable.
Its reference defaults to the recorded Linux VM SHA-256
`289fea435e23c025598b4983ea19d2962a0cdab916d853b8ddeb1cf0c03dd9d8`.
Historical packets always require that recorded binary identity. The audit
reports the VM hash, selected core hash and RTL revision separately.

Run the evidence mutation tests against a completed MicroPython run with

```sh
BUSCRAFT_MICROPYTHON_EVIDENCE=build/controller-new-supported-20mhz-v1-128K \
BUSCRAFT_MICROPYTHON_BINARY="$vm" \
  python -m unittest discover -s test -p test_micropython_controller_audit.py
```

## November 24 final-RTL check

On macOS arm64, Unix MicroPython v1.26.1 with a 128 KiB heap and CPython
passed all 13 cases at 20 MHz and all 14 at 40 MHz. The pin, bus, event and
output traces matched byte for byte across both interpreters at each clock and
also matched the retained 256 KiB Linux VM traces. The 128 KiB VM had 42,176
bytes free after collection at 20 MHz and 41,952 at 40 MHz. The local receipt
is `build/controller-review-20261124/verification.json`. The 40 MHz pair
was rerun after both initial launchers exceeded their 900-second wall limit.
Only the simulation launcher changed between the accepted 20 and 40 MHz runs.

## Earlier evidence

The October 17 [runtime qualification and memory repairs](../../docs/micropython-controller-check.md)
apply to the historical 20 MHz RTL. The retained October 29 run at 40 MHz used
`experiments/hardware_extension/rtl/flex_core.v`. The auditor recognizes the
exact source combinations for both. The October 17 128 KiB checkpoint with
36,224 bytes free belongs to that earlier workload and source snapshot.

The first broad final-RTL runs passed at 256 KiB and exhausted 128 KiB while
the fixture retained its reports. The retained runs and failure logs are under
`build/max31855-final8-qualification/compat-controller/results/`. Each new simulation
records the memory remaining after collection at its own final checkpoint.

## Limits

The socket facade models the board API. Its observations cover public RTL pins,
modeled time and the Unix interpreter. RP2350/SDK memory, USB and interpreter
wall time, PWM registers, pad timing and physical board
operation require separate measurements. The MCP stimulus is a specified I²C
vector. Linux driver/application execution has a separate fixture.
