# Buscraft hardware and tests

For the full machine, see the [Buscraft instruction set and loader](../../docs/isa.md). This page focuses on the six word operations and how to test them.

The routed top keeps the module name from the 40 MHz four-engine design for fixture compatibility. Read the hardware identity before uploading. The 50 MHz design returns ISA 7, features 03FF and profile 0701. Use [WideLink](../../demo/asic-bringup/diagnostic_host.py) with profile `flex-quad-wide-v1` and instruction set `word16-v1`. The older QuadLink must reject this identity. The service simulation uses the `simulated-50mhz-v1` clock profile.

Each of the four engines has one private 16-bit W register. The host, shifter, RX and ACC remain byte-wide. Each operation below takes one engine cycle. W resets to zero on start. The existing shared memory operations transfer an ACC and RX pair.

| Opcode | Assembler | Effect |
| --- | --- | --- |
| 4B00 | word_clear | W becomes zero |
| 4B01 | word_ones | W becomes FFFF |
| 4B02 | word_load | W takes ACC in its high byte and RX in its low byte |
| 4B03 | word_read | Copy W back into ACC and RX |
| 4B04 | word_add | Add the ACC and RX pair to W modulo 65,536 |
| 4B05 | word_crc16 | Update W with RX using the reflected A001 polynomial |

Opcodes 4B06 through 4BFF fault. The [one-engine Modbus example](../../examples/build7/README.md) uses a live CRC and a 16-bit counter. [The FPGA test](../../fpga/build7/README.md) covers concurrent sensor emulation, monitoring and an SPI to UART bridge.

## Pins, clocks and memory

The 8 × 4 design runs at 50 MHz, or 20 ns per clock. Each engine has
512 words of 16-bit instruction SRAM. A fifth 512 × 16 SRAM holds shared
data. The first 512 active clocks clear that memory. The controller then
grants each engine one fixed slot every four clocks. A load or store
waits for its slot. The [mailbox example](../../examples/build7/bridge/README.md)
uses this memory while the [three-bus example](../../examples/build7/buses/README.md)
uses public pin loopbacks.

At START, the four output latches hold `0001` and all drivers are off.
Enabling logical pin 0 immediately would drive it high. Set the intended
level with `OUT` before enabling a driver with `DIR`, especially on an
open-drain bus.

| Pins | Signal |
| --- | --- |
| UI0 | Toggle request after setting the other inputs |
| UI1–2 | Select low nibble, high nibble, command or read |
| UI3 | Select the low bit of the engine number |
| UI4–7 | Supply the data nibble or read selector |
| UO0 | Acknowledge the request toggle |
| UO1–4 | Return the selected read nibble |
| UO5, UO6, UO7 | Running, done or paused, and fault or loader error |
| UIO0–7 | Eight configurable bidirectional protocol pins |

Read selectors `E` and `F` choose banks 0–1 and 2–3. Each engine sees four
logical pins. Each nibble of a route descriptor selects a physical pin
in its low three bits and reserves output permission in its high bit.
Logical pin zero uses the least significant nibble. At reset engines 0
and 1 own UIO0–3 and UIO4–7. Engines 2 and 3 observe those same groups
with outputs disabled. A stopped owner must release a pin before another
engine can reserve it.

## Clocking and host contract

Instruction SRAM now reads the selected next address on the rising edge. This allows one full cycle for decode. A stopped engine can still have the speculative next instruction at its SRAM output on the first stopped edge. Command `0x26` therefore captures the addressed word on the following edge, before another synchronized request can arrive. Read the result via acknowledged selectors 6 through 10. A change to the engine selection also needs a rising edge to reach status. Hold the bundled selector and payload stable before toggling REQ and through ACK.

Reset and disable mask the outputs even with the clock stopped. A rising edge is required to restore permission. A disable pulse between rising edges can mask outputs without stopping the internal program. Keep disable asserted across a rising edge to stop execution.

## Local checks

Run from the source root with Python 3.11 or later and Icarus on PATH. Choose a new output directory for each host capture. The tests use public pins. The mutation checks deliberately break three internal store guards in temporary copies.

~~~sh
bash experiments/build7/test.sh
bash experiments/build7/readback.sh
bash experiments/build7/boundaries.sh
python3 -B experiments/build7/mutations.py
python3 -B -m experiments.build7.words build/word-check
PYTHONPATH=test:. python3 -B -m unittest test_program_upload test_protocol_program test_edge_identity
~~~

For functional gates, set NETLIST and CELLS for the three shell commands and pass --netlist and --cells to the Python word check. The word check verifies every instruction slot on each engine, then reads both bytes at every checkpoint. It uses the standard 123456789 check value 4B37 and partitions all 256 possible input bytes among four streams. These tests have no propagation delays. The [saved RTL and gate recordings](../../results/build7/words/) can also be compared offline.


## Cocotb regression

With Icarus and the dependencies in [test/requirements.txt](../../test/requirements.txt),
run these commands from the repository root.

```sh
make -C test
python3 -B tools/check_rtl_test_results.py test/results.xml --profile flex-quad-wide-v1
```

The six public-port smoke tests use engines 0 and 1 and check the observed
20 ns clock. The shell and word tests above also exercise engines 2 and 3.
For an additional end-to-end simulation of the board service, run
`PYTHONPATH=test:. python3 -B -m unittest test_quad_firmware test_clock_profiles`.
It uploads through the two engine banks, transfers a shared word and
checks that the 50 MHz service rejects an image for the wrong clock.
This uses a simulated SDK and the same public pins.

The shared top name ends in `flex6`. The loader profile and source revision
distinguish the 50 MHz design from its 40 MHz predecessor.
