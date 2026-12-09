# Solder-free MCP23017 fixture connectors

October 2, 2026. This separate plan connects the existing MCP firmware kits to
three Pico H boards and the inspected ULX3S profile. It does not modify or reuse
the EEPROM fixture's contact schedule. No parts have been ordered, assembled,
programmed or measured.

The FPGA now needs **26 signal contacts**, so the earlier 25-contact connector
cannot carry the complete design. Select an enclosed **44-contact, three-row
DB44HD** pair for FPGA, retaining the HOST 37, RECORDER standard two-row 15 and
CONTROLLER 9 pairs. Their nominal shell families are distinct within this
fixture. A second 37 pair would remove that role distinction; the reviewed
Winford 50-pin product is a larger bare board and adds mounting work. The
44HD option retains the enclosed, screw-terminal arrangement. Keep the old
EEPROM connectors away from this fixture and label every pair.

Use the [contact and junction schedule](CONTACTS.md) with the
[machine-readable plan](connectors.json). Each D-sub pair mates directly;
no D-sub cable is required. Mount components on an insulating base with space
for thumbscrews and withdrawal, covers and restrained wires. These are logical
assembly instructions, not verified mechanical drawings.

## Component quantities

Prices are observed supplier page values on October 2, 2026, excluding tax and
shipping. Winford describes its products as normally stocked; this is not a
reserved inventory check.

| Part | Quantity | Observed subtotal | Primary source |
| --- | ---: | ---: | --- |
| Adafruit 5095 assembled Pico terminal carrier | 3 | $74.85 | [Adafruit](https://www.adafruit.com/product/5095) |
| HOST: BRKEAD37F-R and BRKEAD37M-T | 1 each | $77.05 | [Winford 37](https://www.winford.com/products/brkexd37.php) |
| FPGA: BRKEAD44HDF-R and BRKEAD44HDM-T | 1 each | $106.00 | [Winford 44HD](https://www.winford.com/products/brkexd44hd.php) |
| RECORDER: BRKEAD15F-R and BRKEAD15M-T | 1 each | $37.45 | [Winford standard 15](https://www.winford.com/products/brkexd15.php) |
| CONTROLLER: BRKEAD9F-R and BRKEAD9M-T | 1 each | $31.05 | [Winford 9](https://www.winford.com/products/brkexd9.php) |
| Passive BRK2X20-L-FT header breakout | 2, conditional on header selection | $72.80 | [Winford 2×20](https://www.winford.com/products/brk2x20.php) |
| CAB-13028 socket/socket 40-wire, 6-inch, 2.54 mm cable | 2, male-vertical board-header option only | $8.00 | [SparkFun](https://www.sparkfun.com/raspberry-pi-gpio-ribbon-cable-40-pin-6-rpi-3-rpi2-b.html) |
| WAGO 221-415 five-clamp commoning block | 13 independent blocks; spare useful | Not priced | [WAGO family](https://www.wago.com/gb/products/electrical-interconnections/splicing-connectors-221) |
| Vishay MRS25000C4701FCT00, 4.7 kΩ | 2 | Not priced | [Vishay MRS25](https://www.vishay.com/docs/28724/mrs16m25.pdf) |
| Vishay MRS25000C1002FCT00, 10 kΩ | 3 | Not priced | [Vishay MRS25](https://www.vishay.com/docs/28724/mrs16m25.pdf) |
| Insulated 24 AWG copper wire, labels, base, restraints and tools | As needed | Not priced | See assembly notes below |

Carriers, the eight D-sub halves and two passive header breakouts total
**$399.20**. Conditional ribbon cables add **$8.00**; SparkFun currently marks
CAB-13028 in stock. This subtotal excludes FPGA, Pico H boards, USB cables/hub,
junctions, resistors, meter, tools, base, shipping and tax. See the
[purchase brief](../../docs/archive/notes/mcp23017-purchase-brief.md) for the board selection
and remaining supplier facts.

The 44HD pair costs $52.00 + $54.00 and supports 16–26 AWG conductors in labeled
screw terminals, with strain relief and complementary jack screws/thumbscrews.
The 24 AWG wire is also within the Adafruit carrier's stated 28–12 AWG range.
Winford's [50-pin alternative](https://www.winford.com/products/brkdd50.php)
uses bare boards; it is not selected here. No substitute connector is approved
by a matching contact count alone.

## Required changes from the EEPROM arrangement

- HOST stays at 27 wired contacts, but contact 26 / GP28 becomes **policy output**.
  Its earlier clock-probe connection must be removed for trials.
- FPGA grows from 24 to 26 signals: contact 25 is IRQ and 26 is policy.
- RECORDER contact 6 / GP5 becomes IRQ; contact 7 / GP6 becomes policy. Loader
  request and ACK are still host-checked, but no longer separately recorded.
- CONTROLLER adds contact 5 / GP6 for IRQ, bringing it to five signals.
- Add a 10 kΩ IRQ pull-up and a 10 kΩ policy pull-down. Keep policy and reset
  pull-downs physically on the FPGA side of its removable signal connector.
- REQUEST and ACK now run directly between two endpoints, removing their old
  junction blocks. The full new plan has thirteen blocks: IRQ, POLICY-HARNESS
  and POLICY-FPGA replace those two. PROBE remains a two-contact junction in
  trials and accepts the one moved host lead only during calibration.

Each WAGO block joins all five of its clamps. Never treat it as five isolated
circuits. Use one conductor per clamp; SDA, SCL and GROUND-FPGA each use all
five positions. PULLUP uses four. Use the selected resistor family's nominal
0.6 mm tinned-copper leads, insulating and restraining exposed leads; do not
assume arbitrary thin resistor-kit leads will retain in the clamps. The earlier
[connector review](../../docs/archive/notes/eeprom-fixture-connectors.md) records the shared
wire and resistor terminal fit rationale. Strip to each terminal maker's
specified length, not one length for every terminal type.

## Header and operating boundary

Both FPGA header breakouts are passive, individual-contact adapters. A
Raspberry Pi-specific breakout with internally commoned pins is not a
substitute. Two socket/socket ribbons apply only if the actual board has
fitted male vertical 2×20, 2.54 mm headers. A female right-angle header offer
needs a different checked mating arrangement. Inspect the assembled board and
continuity-map named nets to printed terminals; a cable stripe alone does not
resolve the two ULX3S numbering conventions. Leave unused power terminals
unwired and covered. The fixed header installation must prevent reversed or
shifted remating. No actual unit has been inspected.

All boards use their own USB supplies with fixed common ground; never join
regulator outputs. Isolate all four signal connectors for power or programming
changes. The signal harness is joined only with the intended images loaded,
all boards powered and idle. The selected 10 kΩ reset and policy pull-downs
stay attached to FPGA input and ground even when its signal plug is removed.

Calibration is a separate, powered-off wiring operation detailed in
[CONTACTS.md](CONTACTS.md). Move the one HOST contact-26 lead from POLICY-HARNESS
to PROBE; never bridge the two blocks. Use only the calibration firmware while
it is there. Restore trial wiring while powered off and isolated before
loading a trial host image. This procedure has no physical interlock.

## Logical verification

Run from the repository root with a fresh evidence path:

```sh
python3 tools/check_mcp_fixture_connectors.py --output build/mcp-fixture-new/report.json
```

The checker binds the unchanged logical wiring source, checks all 66 signal/
power contacts and five fixed grounds, traces thirteen junction blocks and
20 direct wires, and exercises all sixteen connector-disconnection combinations
in both trial and calibration mode. It checks board-side pull-down retention,
the removable pull-up source, correct recorder channels and GP28 separation.
Twenty-four deliberate mistakes must be rejected.

These checks do not prove electrical contact, real connector fit, analogue
behavior, GPIO timing, hot-plug suitability or signal integrity. The topology
states are not permission to operate with arbitrary powered subsets.
