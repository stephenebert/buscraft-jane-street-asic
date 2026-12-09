# Final shuttle status and a concrete Linux reference host

**Historical review.** The October 9 organizer FAQ (`docs/organizer-faq-2026-10-09.md`, not included)
supersedes the carrier uncertainty below: the organizers now specify the ETR
board family and 3.3 V board I/O. The exact delivered revision, shuttle mapping
and characterized CMOS5L pad limits remain open. The October 4 source pins and
analysis below are preserved; they are not a current claim that the board
family is unknown.

Reviewed October 4, 2026, America/Los_Angeles. This bounded primary-source
review supplies a candidate host and connection plan. It does not establish
that a particular manufactured board or shuttle has been qualified.

## What is confirmed publicly

The [competition announcement](https://blog.janestreet.com/protocol-emulator-asic-competition/)
still targets CMOS5L, uses the CMOS5L template with a 6x4 allocation, and names
March 2027 as the intended shuttle period subject to foundry scheduling.
It does not identify the final carrier revision, breakout revision, pad
electrical specification, project number or required SDK release.

The [official Tiny Tapeout schedule](https://tinytapeout.com/chips/)
lists **TTIHP27a**, with a March 2027 submission deadline and estimated Q1 2028
shipping. That is a plausible schedule match, **not an explicit organizer
confirmation that this competition uses that exact run**. Both dates are
estimates. No TTIHP27a multiplexer release appeared in the reviewed public
branches or tags.

The current [ETR overview](https://tinytapeout.com/specs/pcb-etr/) describes the
RP2350 carrier and replaceable breakouts. Its existence does not identify the
board that winners will receive. The [generic GPIO limits](https://tinytapeout.com/specs/gpio/)
explicitly name SKY130 pads; those voltage/current/frequency figures must not
be substituted for final CMOS5L limits.

Public references resolved during this review:

| Component | Reference | Commit |
| --- | --- | --- |
| ETR carrier, candidate revision 3.3 | `tt-demo-pcb/main` | `bbf3dd1f771d5aed249b07ddf130b3ddc8261d60` |
| Tiny Tapeout MicroPython SDK | `tt-micropython-firmware/main` | `d485c7a9986336024e35d790568fca33be1c5665` |
| CMOS5L template | `ttihp-verilog-template/cmos5l` | `b86a2a781484bcab7ba522dc5de540086695a430` |
| CMOS5L prototype multiplexer | `tt-multiplexer/ihp-sg13cmos5l` | `3e496494ee9f543ec4b84e5e71bdaee25e958ce1` |
| Breakout repository | `breakout-pcb/main` | `4b6545f85a403a3ef598b47fe115e317cda28e46` |

The multiplexer commit is also tagged `ttihp0p4-release`; it is not a final
March 2027 release. Raw-source hashes, retrieval time and reference resolutions
are in [the source receipt](../../../experiments/linux_host_bridge/source-audit.json).

## Selected Linux reference

Use **Raspberry Pi 4 Model B / BCM2711**, a separate Linux controller from the
ETR's RP2350. [Raspberry Pi's hardware documentation](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#gpio-and-the-40-pin-header)
identifies GPIO2/3 as I2C data/clock, GPIO inputs as interrupt-capable, and the
GPIO domain as 3.3 V. GPIO2/3 already have fixed pull-ups. Inventory those and
any breakout pull-ups before assigning an effective resistance or capacitance.
The previous 4.7 kΩ delay profiles are not measurements of this Pi network.

| Signal | BCM GPIO | Physical header pin | Connection |
| --- | --- | --- | --- |
| SDA | 2 | 3 | MCP SDA and ASIC observation P0 |
| SCL | 3 | 5 | MCP SCL and ASIC observation P1 |
| Parent IRQ input | 17 | 11 | External AND-gate output |
| Other IRQ output | 27 | 13 | Separate AND-gate input, idle high |
| Ground | Not applicable | 6, for example | Common signal ground |

The [official pinout](https://www.raspberrypi.com/documentation/computers/images/GPIO-Pinout-Diagram-2.png)
distinguishes header positions from GPIO numbers. Disable conflicting overlays
and do not connect the independent 3.3 V regulator outputs together.

At the preserved Linux revision `50bdc4d44110acb5f45670227b16b9fbbaf08527`,
the [BCM pin controller](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/pinctrl/bcm/pinctrl-bcm2835.c)
supports low-level interrupts using `handle_level_irq`; its BCM2711 GPIO
controller does not sleep when accessing pins. The
[I2C driver](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/i2c/busses/i2c-bcm2835.c)
uses `clock-frequency`, rounds the divider upward to an even integer, and
provides normal I2C transfers. The
[pinmux definition](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/arch/arm/boot/dts/bcm283x.dtsi)
selects GPIO2/3 for I2C1. A request for 83,333 Hz is a configuration request;
it does not establish the assembled bus's high/low or START/STOP timing.

The [MCP driver's IRQ request](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/pinctrl/pinctrl-mcp23s08.c)
uses shared, oneshot, low-level IRQ handling. These source contracts support
the selected adapter design. The existing QEMU `virt` execution is not a Pi4
boot or a test of its peripheral hardware, installed firmware or device tree.

## Concrete interrupt gate candidate

Use a **TI SN74LVC1G97DBV**, a six-pin SOT-23 Schmitt-input configurable gate,
on a correctly mapped carrier. Its
[SCES416N data sheet](https://www.ti.com/lit/gpn/SN74LVC1G97) gives the AND
configuration: tie In1/pin 1 to ground; connect MCP INTA to In0/pin 3 and Pi
GPIO27 to In2/pin 6. Y/pin 4 goes to Pi GPIO17. Pin 2 is ground and pin 5
is the qualified 3.3 V supply. Put 100 nF local bypass capacitance across
power/ground. Both signal inputs idle high. This preserves `IOCON=0x08`
without joining push-pull outputs. Schmitt inputs accommodate slower edges.

With a single high-impedance Pi input and pulls disabled, the gate's
100 µA output specification (`VOH >= VCC - 0.1 V`, `VOL <= 0.1 V`) exceeds
the Pi's 2.0/0.8 V input requirements at 3.3 V. Input thresholds are tabulated
at 3.0 V (`VT+ <= 1.87 V`, `VT- >= 0.84 V`), not a separate 3.3 V point.
Do not turn interpolation into a guaranteed bound.

The [MCP data sheet](https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP23017-MCP23S17-16-Bit-IO-Expander-with-Serial-Interface-DS20001952.pdf)
also specifies INT output drive at particular 1.8/4.5 V test points rather
than a complete 3.3 V load table. Thus the entire input-side DC chain remains
a qualification item: confirm the assembled INTA and GPIO27 levels, loading
and switching margins against the gate before calling it electrically proven.
Gate selection and the truth table are concrete; manufactured behavior is not
measured here. Bias both gate inputs high while their owners are unconfigured;
qualify the resistor values and total load together.

## Final acceptance information still required

Before connecting the final chip, record the organizer's actual shuttle and
breakout revisions, carrier identity, project identifier, SDK version and
CMOS5L supply/pad specifications. Bind the existing connection contract to
those identities and verify loaded levels, pull-up resistance, capacitance,
clock duty cycle and bus timing. The exact startup and arming implementation
can be tested now; missing manufacturer specifications cannot be replaced by
an additional simulated constant. No purchase or external inquiry was made
for this review.
