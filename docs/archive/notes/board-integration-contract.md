# Legacy physical connection contract (`legacy-v1`)

**Profile boundary:** the connector table and delay-envelope evidence below
belong to the accepted single-engine chip. For the two-engine `flex-v2` chip,
use the [migration wiring table](../../flex-migration.md): all UIO pins belong to
protocol engines and the Pico UIO output-enable mask is zero. Engine 0 uses
UIO 0/1/2 for SDA/SCL/event; engine 1 uses UIO 4/5/6. REQ/command/engine
selection are on UI 0–3 and ACK is on UO 0. The old REQ and command connections
must not drive engine 0's pins. The reviewed carrier net assignments remain
reference material; final board identity and electrical compatibility still
require confirmation. Old board-delay receipts do not become candidate
measurements through this software migration.

Reviewed October 4, 2026 (America/Los_Angeles). This is an engineering contract
for a future bench using our fabricated CMOS5L design, a Tiny Tapeout ETR demo
board and an external MCP23017. It is not an assembled-board test. The current
public competition brief still targets the March 2027 shuttle subject to the
foundry schedule; its final breakout, pin assignment and electrical limits are
not yet established by that announcement.

The autonomous application observes another controller's I2C bus and drives a
separate peripheral input. It does not require Linux to bit-bang the ASIC loader
or require the ASIC to emulate the MCP23017 itself. The demo-board RP2350 owns
the ASIC loader, project clock and reset. A separate Linux host owns the external
I2C bus and receives the peripheral's interrupt.

## Candidate board and net map

The audited board source is **ETR revision 3.3**, repository commit
`bbf3dd1f771d5aed249b07ddf130b3ddc8261d60`. Its PCB title block identifies revision
3.3 and date 2026-06-23. This is a candidate carrier, not a promise about the
board the competition will supply. The earlier TT04–TT08 RP2040 board is a
different revision and must not inherit these header or MCU pin numbers.

The following connector numbers come from the PCB's actual footprint/net
assignments. Confirm connector orientation and the manufactured revision before
using them; names below are electrical nets, not physical Raspberry Pi header
numbers.

| ASIC signal | ETR 3.3 connection | Owner and connection |
| --- | --- | --- |
| `ui_in[7:0]` | RP2350 GPIO17–24; J14 pins 1–4 and 7–10 | RP2350 drives the eight loader data bits. No external controller or enabled input DIP switch may drive them. |
| `uio[0]` REQ | RP GPIO25; J15 pin 1 | RP2350 output; initialize to zero. |
| `uio[1:2]` command | RP GPIO26–27; J15 pins 2–3 | RP2350 outputs; initialize to zero. |
| `uio[3]` ACK | RP GPIO28; J15 pin 4 | ASIC output, RP2350 input. |
| `uio[4]` / P0 | RP GPIO29; J15 pin 7 | **SDA observation input**. Connect to the Linux controller/MCP23017 SDA net. ASIC and RP2350 must not drive it. |
| `uio[5]` / P1 | RP GPIO30; J15 pin 8 | **SCL observation input**. Connect to the Linux controller/MCP23017 SCL net. ASIC and RP2350 must not drive it. |
| `uio[6]` / P2 | RP GPIO31; J15 pin 9 | **ASIC stimulus output**, wired only to MCP23017 GPA0 and an optional high-impedance observer. RP2350 remains input. |
| `uio[7]` / P3 | RP GPIO32; J15 pin 10 | Unused by this program; keep ASIC and RP2350 as inputs and establish a quiet bias. It is not the MCP interrupt input in this autonomous application. |
| `uo_out[7:0]` | RP GPIO33–40; J16 pins 1–4 and 7–10 | ASIC readback/status; RP2350 inputs. The board's display also loads these nets. |
| `clk` | RP GPIO16; `/project_clk` net | RP2350 is the sole clock source, with 20 MHz as the tested target. No external clock or manual stepping during a run. |
| `rst_n` | RP GPIO14; J9 pin 2 | RP2350 asserts low and releases as specified by the startup helper. No uncontrolled button activity. |
| Common ground | J15 pins 5 and 11 | Join controller, peripheral, gate and demo-board signal grounds. |
| Candidate I/O supply | J15 pins 6 and 12, `+3V3` | This net is 3.3 V on the reviewed carrier. Verify the final CMOS5L breakout's I/O supply and compatibility before attaching signals. Do not join unrelated supply outputs. |

**This is not the generic Tiny Tapeout I2C Pmod assignment.** That recommended
assignment puts SCL/SDA on `uio[6:7]` in the lower row. Our current firmware puts
SDA/SCL on `uio[4:5]`, while `uio[6]` actively drives the stimulus. A generic I2C
Pmod must therefore not be plugged in as though it were pin-compatible. Use
individual, checked signal connections or a specifically mapped interposer.

For the external MCP23017, use a common compatible 3.3 V domain, address
`0x20` with A2:A0 tied low, a defined reset, local supply decoupling, and a
defined low level on GPA0 before arming. A modest external pull-down can keep
GPA0 low while the ASIC is reset or releases its outputs. The exact resistor,
load and regulator current budget must be selected against the final devices;
this source review does not measure them. Leave unused input pins at defined
levels according to the peripheral's data sheet.

The current **DS20001952E** MCP23017 data sheet specifies GPA7 and GPB7 as
output-only, and requires setting their direction bits to zero via I2C. A
physical-target configuration must set GPIO7 and GPIO15 to output-low and leave
those pins unconnected. This differs from the all-input reset/configuration
used in our original full-Linux matrix. Preserve that original evidence and
qualify this physical-target configuration as a separate case; do not silently
assign its results to the earlier configuration.

## Shared interrupt connection

Our saved full-Linux runs write `IOCON=0x08`. Bit 2 (`ODR`) remains clear, so
MCP23017 INTA is an **active-low push-pull output**, not an open-drain output.
The kernel fixture combines interrupt sources logically; its successful run
does not demonstrate that two physical outputs can be wired together.

To preserve the original peripheral configuration, give MCP23017 INTA and a
separate controlled active-low source their own inputs on a compatible 3.3 V
two-input **AND gate**. The gate output drives one Linux GPIO interrupt input.
Both input sources must idle high. The Boolean relation is
`parent_irq_n = mcp_inta_n AND other_irq_n`. This asserts the parent when either
source asserts, without joining the two output drivers. Check the actual gate's
thresholds, drive, propagation, power-up state and decoupling when selecting it.

Alternatively, explicitly enable the MCP's `drive-open-drain` property and use
only open-drain sources with an appropriately sized shared pull-up. That is a
different configuration and needs its own execution and electrical evidence.
Do not wire the unchanged `IOCON=0x08` INTA output directly to another output
that can drive low.

The separate source matters functionally. It starts a shared interrupt while
the MCP has no pending flag; our ASIC then changes GPA0 during the MCP driver's
INTF read. An MCP-only interrupt wire cannot produce that initial condition.
The physical fixture needs a small handler for the other source that releases
it once serviced, a level-low shared parent, and an actual host interrupt
controller supporting those semantics. Its GPIO number and device-tree node
are host-specific. Merely connecting INTA to an arbitrary Linux GPIO is not a
complete reproduction of the test.

## Controller, SDK and startup contract

Use the pinned Tiny Tapeout SDK
`d485c7a9986336024e35d790568fca33be1c5665` or review the differences in the actual
installed version. The ETR GPIO map in that revision agrees with the PCB map
above. Instantiate the correct board type; the SDK also supports different
maps for older and prototype boards.

1. Establish sole ownership of project selection, reset and clock, put input
   DIP switches off, and disable automatic project configuration and the
   software manual-clock monitor. Do this before attaching or enabling other
   bus participants.
2. Use the existing [startup helper](../../../demo/asic-startup/README.md) and
   [qualified-reset contract](asic-reset-interface.md). Hold REQ, command and
   data at zero, select while reset is asserted and clock is low, restore the
   loader's directions after selection, clock reset, release low, and supply
   the documented idle clocks. Selection alone is not initialization.
3. Keep RP2350 bidirectional output enables exactly `0x07`: only REQ and the
   two command bits are outputs. ACK and all four protocol pins remain RP2350
   inputs. This is **RP output enable**, distinct from the ASIC's own
   `uio_oe` signal. The loaded program drives only ASIC P2; it leaves SDA and
   SCL undriven.
4. Explicitly disable RP2350 internal pulls on SDA and SCL. The pinned ETR
   `default_pull()` selects pull-downs, `begin_inputs_all()` installs them, and
   `StandardPin.mode` preserves the stored pull. An input direction alone
   therefore does not remove that bus load. In the reviewed API, the
   `StandardPin.pull` setter forwards the value to `machine.Pin.init`; setting
   `tt.pins.uio4.pull = None` and `tt.pins.uio5.pull = None` requests no pull.
   Recheck after any mode change or board reinitialization.
5. Load the complete saved program with the checked request/ACK protocol and
   explicitly issue START. Confirm running status and no loader/execution
   fault. Keep selection and clock ownership fixed through the experiment.
   Start the external test within the current **52.416 ms** watchdog window
   at 20 MHz. Laptop USB latency or an arbitrary Linux scheduling delay is not
   a bounded arming mechanism; use a coordinated local fixture and record its
   actual timing.
6. Stop, reset or reload only after quiescing the external experiment. A
   watchdog release establishes that the ASIC stops driving; it does not
   establish peripheral recovery or that the Linux driver can be unloaded.

The SDK clock function searches for an RP system-clock/divider combination
and reports its actual PWM frequency. The parameter names still mention
RP2040, even on the supported ETR RP2350 board. Treat 20 MHz as a requested and
then checked frequency, not a frequency guaranteed by the function name. Clock
readback is useful configuration evidence; a physical scope remains necessary
to establish pad duty cycle, frequency and slew. Stopping the reviewed SDK
clock relinquishes pin direction, so the existing helper deliberately retakes
ownership before parking it low.

## Electrical and timing envelope

Begin with **Standard-mode timing at no more than 100 kHz**, not a faster bus
inferred from the 20 MHz core clock. The new delay experiment uses slower
6 µs high/low commands (about 83.3 kHz) and 7 µs framing guards; a nominal
100 kHz host configuration does not automatically satisfy that envelope.
SDA and SCL need pull-ups to the compatible I/O rail and a
bounded total capacitance including the Linux host, MCP23017, ASIC pad,
RP2350 input, wiring and recorder. Inventory existing breakout pull-ups: parallel
resistors change sink current and rise time. A digital pull-up primitive is not
evidence of an adequate physical resistor.

The data-sheet conditions include rise/fall, data setup, START/STOP framing,
and high/low periods at the actual peripheral pins. The separate delay-envelope
experiment may test declared approximations; it cannot establish the future
shuttle's pad thresholds, package delay, capacitance or analog metastability.
Use its measured-in-simulation limits only with its recorded assumptions.
The [electrical source review](board-delay-envelope-sources.md) records the
specific data-sheet and library versions and separates specifications from
chosen sensitivity ranges.

The CMOS5L prototype multiplexer is also pinned. Its `tt_ihp_gpio.v` passes
`pad_oe` to the IHP cell's active-high `c2p_en`; the corresponding controller
performs the positive-polarity path (`tt_defs.vh.mak` defines negative polarity
only for SKY130), and the supplied functional cell model
drives the pad when enable is one. The wrapper requests 30 mA pad variants.
These establish a source-level wiring interpretation, not permission to assume
a 30 mA board load or to copy SKY130 electrical limits. The general Tiny Tapeout
GPIO page explicitly describes SKY130 pads and historical measurements; those
numbers are not CMOS5L characterization.

The historical prototype configuration names separate 1.5 V core and 3.3 V
analog power-gate domains. That is not the supply specification for the current
Buscraft circuit or a delivered board. The current qualified standard-cell
library uses a nominal 1.20 V core corner. Neither value authorizes wiring an
external supply to the ASIC. The final breakout must provide its specified core
and I/O rails; the carrier's RP2350 supply is not a substitute CMOS5L core supply.
Use the [current board review](current-board-review.md) with the delivered
board's documentation.

Before attaching a manufactured chip, bind this candidate map to its final
shuttle/breakout revision, selected pad library and supply rails. Then verify
voltage, input thresholds, output levels under load, pin ownership, signal
rise/fall and the injection window. The exact final shuttle identity and
electrical specifications are the remaining external inputs; another invented
simulation constant cannot replace them.

## Implementation status after the Linux-host supplement

The [full-Linux integration](full-linux-integration-review.md) executes the
complete driver, kernel interrupt dispatch and application against RTL. Its
original `kernel_fixture.c` remains a virtual I2C/IRQ fixture. The separate
[Linux-host supplement](linux-host-bringup-review.md) now supplies a Raspberry
Pi 4 reference overlay, physical second-source module and USB arming runner,
plus a continuous-clock RP controller. The actual module executes in a Linux
kernel test with virtual GPIO wires; the continuous controller executes
against real RTL with a free-running modeled clock. These are separate tests,
not a complete physical Pi/RP/ASIC execution.

The [manual-clock loader](../../../demo/asic-bringup/README.md) remains available for
isolated smoke tests. The new continuous controller changes clock ownership
under asserted reset and reloads the image after that handover. Its host lease
and locally latched P2 receipt reject late attempts rather than assuming USB
or Linux scheduling meets the watchdog window. The current data-sheet GPIO7/15
configuration has also been exercised through three complete-driver Linux runs.

Final shuttle/breakout identity and electrical limits remain external inputs.
The new [source review](final-shuttle-status-2026-10-04.md) identifies the candidate
host and gate, including the Pi's existing I2C pull-ups and unmeasured loaded
signal margins. No physical setup or manufactured chip has been tested.

## Primary sources

Accessed October 4, 2026 (America/Los_Angeles); live branch identities were
resolved from the public GitHub API during this review.

- [ETR PCB source, revision 3.3](https://github.com/TinyTapeout/tt-demo-pcb/blob/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/tinytapeout-demo.kicad_pcb)
  supplies the connector net map; the same revision's
  [README](https://github.com/TinyTapeout/tt-demo-pcb/blob/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/README.md)
  supplies the RP2350 mapping and board context.
- [Official ETR overview](https://tinytapeout.com/specs/pcb-etr/) identifies the
  current RP2350 carrier and its SDK; [recommended Pmod assignments](https://tinytapeout.com/specs/pinouts/)
  show why this application's wiring must be explicit.
- [Pinned SDK ETR GPIO map](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/pins/gpio_map_dbv3.py),
  [pin initialization](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/pins/pins.py),
  [individual pin controls](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/pins/standard.py),
  and [clock/reset controls](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/demoboard.py).
- [CMOS5L template](https://github.com/TinyTapeout/ttihp-verilog-template/tree/b86a2a781484bcab7ba522dc5de540086695a430),
  [prototype pad wrapper](https://github.com/TinyTapeout/tt-multiplexer/blob/3e496494ee9f543ec4b84e5e71bdaee25e958ce1/ol2/tt_top/tt_ihp_wrapper.v),
  [GPIO cells](https://github.com/TinyTapeout/tt-multiplexer/blob/3e496494ee9f543ec4b84e5e71bdaee25e958ce1/rtl/tt_ihp_gpio.v),
  [multiplexer controller](https://github.com/TinyTapeout/tt-multiplexer/blob/3e496494ee9f543ec4b84e5e71bdaee25e958ce1/rtl/tt_ctrl.v),
  [polarity definitions](https://github.com/TinyTapeout/tt-multiplexer/blob/3e496494ee9f543ec4b84e5e71bdaee25e958ce1/rtl/tt_defs.vh.mak),
  and [CMOS5L configuration](https://github.com/TinyTapeout/tt-multiplexer/blob/3e496494ee9f543ec4b84e5e71bdaee25e958ce1/cfg/ihp-sg13cmos5l.yaml).
- [Microchip MCP23017 product page](https://www.microchip.com/en-us/product/mcp23017)
  and its current [DS20001952E data sheet](https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP23017-MCP23S17-16-Bit-IO-Expander-with-Serial-Interface-DS20001952.pdf),
  especially the IODIR and IOCON descriptions. Historical
  [DS20001952C](https://ww1.microchip.com/downloads/en/DeviceDoc/20001952C.pdf)
  also defines ODR=0 as active-driver interrupt output.
- [Pinned historical Linux driver's IOCON setup](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/pinctrl/pinctrl-mcp23s08.c)
  and our preserved `matrix-01/*/wire/observations.json` establish the actually
  executed `IOCON=0x08` configuration, rather than assuming an open-drain IRQ.
- [Current competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
  and the separately recorded [organizer clarification](organizer-reset-clarification.md)
  establish the planning target and acceptance of documented startup; neither
  supplies a final manufactured-board electrical certificate.
