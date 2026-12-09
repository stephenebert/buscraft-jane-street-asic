# Simulating Buscraft on a ULX3S

This offline build targets the ULX3S v3.1.7 with LFE5U-85F-6BG381C.
It connects the four-engine top to eight bidirectional pads and a 25-to-50 MHz
PLL. The FPGA substitutes one synchronous block RAM for each of the five
512 × 16 SRAM instances. Each instance uses the clock supplied by the core.
The adapter supports full-word reads and writes with test inputs disabled.

## Reproduce

Use Python 3.9+ and the local OSS CAD Suite from the existing
[board toolchain](../ulx3s/runtime-lock.json). Put its bin directory on PATH
and run from the source root. Choose a fresh output directory each time.

```sh
python3 -B -m fpga.build7.build ../fpga-test/new-run
```

Add `--simulation-only` for an Icarus-only run. The full command also
generates the PLL with ecppll, synthesizes with Yosys, places and routes
using nextpnr-ecp5 seed 1, checks the reported internal clock and all 32
package sites against the board map and Trellis database, then packs a
volatile image with ecppack. The output holds the source and firmware hashes,
three raw connector captures, the generated LPF and pin map, timing report,
tool logs and image digest. The FPGA files use the existing
[board and Project Trellis notices](../ulx3s/THIRD_PARTY.md). The PLL
generation arguments appear in the output's commands.json.

## Read the results

The [original four-engine demonstration](../../examples/build6/README.md)
used a 40 MHz core clock, 1 MHz SPI and 1 Mbaud UART. This FPGA build keeps
the same cycle counts and runs all four engines, their instruction memories
and the shared data memory at 50 MHz. The routed design derives this clock
from the board's 25 MHz input. Its final nextpnr estimate is the internal
timing limit for this particular placement and routing.

The connector simulation supplies an ideal 20 ns clock. The bench checks
release during reset and lost lock, the 1 MHz diagnostic probe, all four
loaders, and a byte carry and CRC check per engine. Hexadecimal 12FF + 0102
must give 1401. CRC-16/MODBUS over ASCII 123456789 must give 4B37. The
loader reads both bytes during separate pauses. These two checks run after
the firmware demonstration and a simulated lock loss.

Each firmware trial drives the HX711 reader and SPI controller and captures
48,440 consecutive samples from the eight resolved pads. The Python decoder
uses the floating state of the undriven MISO pad to check drive windows.
It checks seven sensor words, fourteen live SPI CRC replies and 28 UART
bytes per trial. Both serial links use 40 core clocks per bit here, giving
1.25 MHz SPI with one extra bit for turnaround and 1.25 Mbaud UART. The
sensor uses shortened conversion waits and test words A = 923456 and
B = 61C387 in hexadecimal. Each sensor clock half-period lasts 100 cycles,
or 2 µs at 50 MHz.

| Trial | Expected observation |
| --- | --- |
| Healthy | No alarm. Every UART pair matches its SPI request and checksum. |
| Stale | The first B word repeats A. The alarm overlaps UART and SPI. The next B word is correct. |
| Wrong address | The UART program reads the cleared location. Thirteen pairs differ, and the zero pair still agrees. |

Check simulation.json and the three run.log files for those outcomes.
The place-and-route result in result.json describes internal FPGA timing.
The simulator uses the RTL with inferred RAM and an ideal clock. External
delays, physical PLL behavior, board measurements and ASIC timing require
their own evidence. The build does not access a programmer or USB device.

## First physical checks

1. Match the actual board revision, package, 3.3 V banks, header orientation
   and continuity to the generated pins.json and the
   [board source records](../ulx3s-mcp/board-sources.json). Use the named nets.
   The old EEPROM harness assigns four of the following nets to loader control.
   Disconnect it before configuring this profile. These outputs support
   push-pull drive. Keep other drivers released on the chip's output pins.
2. Isolate peripherals and hold reset low with inputs at zero. Record the
   board identity, bitstream digest and instrument settings. When a matching
   board is available, use a volatile load. Check the reset state and idle
   pads, release reset, allow PLL lock and 512 active clocks for shared RAM
   initialization, then measure the 1 MHz probe.
3. Use UI0 as request, UI1–2 as transport, UI3 as engine within the bank,
   and UI4–7 as the nibble. Select bank E or F with transport 3. Keep the
   command stable before toggling request and until UO0 acknowledges it.
   Read profile 0701 on each engine using diagnostic 25 hex. Stop on a
   mismatched identity or unexpectedly driven wire.
4. Load and read back each image in the output's healthy directory. Use
   the routes and order in bench.sv, then repeat with the stale image.
   Record the reader clock, data, alarm, SPI select, clock, MOSI, MISO and
   UART TX. Check for the alarm during frame 4 and a correct frame 5 before
   comparing reader-pin delays. Keep the raw capture and host logs together.
   A physical loader and host stimulus source are still required.

| Pad | ULX3S net | Demo function | Driven by |
| --- | --- | --- | --- |
| 0 | GP4 | HX711 clock | Reader |
| 1 | GN4 | HX711 data | Engine 0 |
| 2 | GP5 | SPI MOSI | SPI controller |
| 3 | GN5 | SPI MISO | Engine 2 during selection |
| 4 | GP18 | Alarm | Engine 1 |
| 5 | GN18 | SPI clock | SPI controller |
| 6 | GP19 | SPI select, active low | SPI controller |
| 7 | GN19 | UART TX | Engine 3 |

UI and UO use the former loader data and status pins respectively. Reset
and probe remain GP10 and GN10. The generated package map records each
header convention and the fixed peripheral control levels.
