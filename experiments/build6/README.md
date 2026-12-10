# Build 6 hardware and verification

> Historical Build 6 tests. The [50 MHz hardware guide](../build7/README.md) describes the current identity and regression commands. Reproducing Build 6 itself requires the corresponding archived RTL.

Buscraft fits four programmable engines and five single-port
IHP memories into the existing 8×4 tile allocation. Each engine has its own
512 × 16-bit instruction SRAM. The fifth SRAM holds 512 shared 16-bit data
words. All four engines share eight physical protocol pins and one loader.
The arithmetic path remains eight bits wide.

- [Read the simulation results](RESULTS.md)
- [See the placed memories](physical/placement.svg)
- [Replay the physical repair](physical/README.md)

## What the extra engines do

- [Sensor, watcher and serial bridge](../../examples/build6/README.md).
  The SPI target publishes a live byte and its CRC in SRAM. UART reads and
  forwards both while the other two engines emulate and check an HX711.
  A deliberately stale reading is reported once, then a correct reading
  follows. The wrong-address control tests the handoff independently.
- [CAN, LIN and SMBus together](../../examples/build6/advanced/README.md).
  Four unchanged Build 5 binaries share the eight pins. The host sends a
  good request, a malformed request and a different good request on each bus.
  The checker looks for simultaneous output activity on all three wires.

## Timing checks

The [serial examples](../../examples/build6/serial/README.md) exercise the
individual SPI and UART programs. The [GPIO replay fixture](gpio/README.md)
defines how to sample inputs driven at the exact clock timestamp.

## Programming the new profile

Select `flex-quad-512` and `shared-sram-v1` to use the new instructions.
The [host implementation](../../demo/asic-bringup/diagnostic_host.py) provides
one QuadLink with four engine views. All views must share one request toggle
and bank state. Discard that link after a reset or disable.

| Operation | Encoding | Effect |
| --- | --- | --- |
| Select engines 0 and 1 | transport 3, nibble E | Restore the default loader bank |
| Select engines 2 and 3 | transport 3, nibble F | Select the upper bank |
| Load shared word | 4C00–4DFF | Read address 0–511 into ACC high and RX low |
| Store shared word | 4E00–4FFF | Write ACC high and RX low together |

UI3 selects the engine within the current bank. Bank changes are acknowledged
individually. Each engine retains its partially staged command. Diagnostics
report ABI 0101, ISA 0006, features 01FF, capacity 0200 and profile 0601 in
hexadecimal. The uploader checks identity before programming. A Build 5
engine has the same instruction capacity and a different hardware identity.

At reset, engines 0 and 1 reserve pads 0–3 and 4–7 respectively. Engines 2
and 3 can read the same pads. An engine must explicitly release its output
reservations before another can claim them, even while idle. A rejected
routing update leaves the previous assignment in place.

After reset release or disable, the shared controller clears all 512 words
in 512 active clocks (12.8 µs at 40 MHz). A shared operation waits until
initialization finishes. Program validity is cleared by reset and retained
through disable. The controller then grants one engine per clock in order
0, 1, 2, 3. Idle slots are unused. A store takes 1–4 clocks including its
slot and a load takes 2–5 including the return cycle. The peak schedule is
one 16-bit transfer per clock across the chip and one per four clocks for a
single engine. Software manages ownership and backpressure. The serial
demo has one mailbox and requires a gap between requests. There is no
dedicated FIFO, atomic read-modify-write instruction or host streaming DMA.

## Reproduce locally

Use Python 3.9 or later and Icarus Verilog from the checkout root.
Choose fresh output directories. These commands run without a PDK.

~~~sh
experiments/build6/test.sh
python3 -B experiments/build6/mutations.py
python3 -B -m unittest test.test_quad_firmware
python3 -B -m examples.build6.run --out build/serial
python3 -B -m examples.build6.advanced.run --out build/buses
python3 -B -m examples.build6.advanced.controls build/buses/pins.csv
python3 -B -m experiments.build6.bench.run --out build/virtual-rtl
~~~

The [public-port test](public_tb.sv) checks all four loader views, word
511, invalid slots, overlapping routes, all four winners in simultaneous
writes to the same address, cross-engine reads of 512 distinct values,
and clearing after reset and disable. Its shorter `+quick` mode omits the
full memory sweeps. The three mutation controls each remove one store
interlock from a temporary RTL copy and require the forbidden value to be
observed at the public readback port.

To repeat the functional public-port test on the routed circuit, set
`NETLIST` to the absolute path of the logical netlist and `CELLS` to the
IHP standard-cell Verilog directory. Rerun `experiments/build6/test.sh`.
The demo READMEs give the corresponding gate commands. See the
[virtual bench](bench/README.md) for propagation delays and timing limits.
