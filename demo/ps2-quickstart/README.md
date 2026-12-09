# PS/2 quickstart

The quickstart runs the four-engine 50 MHz top (`flex-quad-wide-v1`) with the included IHP SRAM models. The program qualifies both lines for 50 µs and uses 2,000 clocks per half-period, giving a 12.5 kHz PS/2 clock.

Choose a byte, assemble it with the Buscraft toolchain, and send it through a
simulated PS/2 link. The testbench loads the program through Buscraft’s public
loader and captures the Clock and Data pins. An independent decoder samples
those pins to recover and check the frame.

Run from the repository root with Python 3.11
or newer and Icarus Verilog (`iverilog` and `vvp` on your PATH). With these
tools installed, both commands work offline.

```sh
python3 -B demo/ps2-quickstart/run.py --byte 0xA5
python3 -B demo/ps2-quickstart/run.py --byte 0xA5 --bad-parity
```

The decoder accepts the first frame with payload `0xA5`. The second command flips
the parity bit of the transmitted frame. The decoder still reads payload
`0xA5` and rejects the frame for `parity`. Each command exits successfully
when it observes the requested outcome. Change `--byte` to any decimal or
`0x` hexadecimal value from 0 through 255.

Each run prints its output directory and saves the assembled `program.hex`,
the raw pin events in `pins.csv`, and the decoder result in `decoded.json`.
`compile.log` and `simulation.log` help diagnose tool or testbench failures.
The default is a fresh `build/ps2-quickstart-*` directory. Use `--output` to
choose an unused path. Pass `--iverilog` and `--vvp` with executable paths
to use tools installed outside your PATH.

This exercise runs a fresh functional RTL simulation of one device-to-host
frame.
