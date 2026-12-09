# MCP23017 physical prototype parts

Checked October 2, 2026. The purchasing candidate is **one ULX3S 85F and
three non-wireless RP2040 Pico H boards**, using the separately prepared MCP
firmware. The FPGA is listed in stock, but its shipped PCB revision and fitted
GPIO headers still need a seller response. Obtain that response before buying
the FPGA and its mating cables. The [prepared inquiry](ulx3s-supplier-question.md)
asks for these facts without asking the seller to guarantee our demonstration.

The current solder-free, removable connector arrangement is relatively
expensive. Prices below are observed public offers, not a cart, reservation or
complete delivered quote. This prototype tests our implementation on an FPGA;
it does not purchase or test a fabricated ASIC.

## Board choice and revision

| Item | Current offer | Selection condition |
| --- | --- | --- |
| [Crowd Supply ULX3S 85F](https://www.crowdsupply.com/radiona/ulx3s) | $275; $8 listed US shipping; direct page says in stock | Exact FPGA `LFE5U-85F-6BG381C`; seller must identify PCB revision and both fitted J1/J2 headers |
| [PiShop Pico H](https://www.pishop.us/product/raspberry-pi-pico-h-pre-soldered-headers/) | Three at $5 = $15; in stock | SKU 35-1, RP2040, presoldered headers, non-wireless |
| [SparkFun Pico H alternative](https://www.sparkfun.com/raspberry-pi-pico-h.html) | $5.50 each; in stock | DEV-20172, same RP2040/header choice; substitute for the three above, not an additional purchase |

Search snippets showed an older ULX3S backorder date; the directly opened
product page showed stock. Neither is a delivery promise. Adafruit's Pico H
listing was out of stock, so it is not the selected Pico source.

The fresh [MCP revision comparison](../../../results/mcp23017_v318_purchase_source_review.json)
checked all **32 selected FPGA signals**, including IRQ and policy, against the
pinned v3.1.7 and v3.1.8 PCB sources. The complete pad/net endpoint sets match;
all 80 header assignments and both connector geometries also match. Vendor
pin functions and banks match the MCP profile. Together with the
[existing power and programming review](ulx3s-v318-compatibility-review.md),
this supports a standard v3.1.8 unit as a purchase candidate.

This comparison does not inspect the seller's unit or change the existing
v3.1.7 build qualification. The source footprints are marked unpopulated, and
the [original campaign](https://www.crowdsupply.com/radiona/ulx3s/updates/thanking-you-and-announcing-our-first-stretch-goal)
described loose headers. That historical statement is a reason to ask about
today's assembly, not evidence that current stock necessarily ships that way.

Request straight male 2×20, 2.54 mm headers already soldered to **both** J1 and
J2, accessible to ribbon sockets. Have the seller identify the mounting side,
provide a current photo, confirm the standard 3.3 V bank setting, and quote any
fitting charge and US dispatch. Female right-angle headers require a different
cable choice. A generic product photograph does not settle this.

## Corrected connector selection

Use the [MCP contact schedule](../../../hardware/mcp23017-fixture/CONTACTS.md), which
is separate from the EEPROM harness. The FPGA now needs **26 signal contacts**;
the old 25-contact connector cannot carry them. The selected replacement is an
enclosed **44-contact high-density D-sub** pair, retaining distinct connector
sizes for the four roles. The units mate directly without a serial cable.

| Part | Quantity | Observed subtotal |
| --- | ---: | ---: |
| [Adafruit 5095 Pico screw-terminal carrier](https://www.adafruit.com/product/5095) | 3 | $74.85 |
| [Winford HOST DB37](https://www.winford.com/products/brkexd37.php): BRKEAD37F-R + BRKEAD37M-T | 1 pair | $77.05 |
| [Winford FPGA DB44HD](https://www.winford.com/products/brkexd44hd.php): BRKEAD44HDF-R + BRKEAD44HDM-T | 1 pair | $106.00 |
| [Winford RECORDER two-row DB15](https://www.winford.com/products/brkexd15.php): BRKEAD15F-R + BRKEAD15M-T | 1 pair | $37.45 |
| [Winford CONTROLLER DB9](https://www.winford.com/products/brkexd9.php): BRKEAD9F-R + BRKEAD9M-T | 1 pair | $31.05 |
| [Winford passive header breakouts](https://www.winford.com/products/brk2x20.php): BRK2X20-L-FT | 2 | $72.80 |

These rows total **$399.20**. Adafruit shows its carrier available to add to
cart. Winford describes the listed units as normally stocked; quantities and
dispatch were not reserved. The carriers omit the Pico itself. The passive
header breakouts preserve separate pins; an ordinary Raspberry Pi GPIO board
that internally joins power pins is not an interchangeable substitute.

Two [SparkFun CAB-13028 40-way, 6-inch socket/socket ribbons](https://www.sparkfun.com/raspberry-pi-gpio-ribbon-cable-40-pin-6-rpi-3-rpi2-b.html)
are $4 each and listed in stock. This choice is conditional on confirmed male FPGA
headers. Verify
mating clearance and continuity on arrival. Restrain the fixed header adapters
and cover unused power terminals. Use printed contact numbers and the confirmed
ULX3S header convention, not the cable stripe alone.

## Remaining materials

| Item | Quantity or requirement |
| --- | --- |
| WAGO 221-415 commoning blocks | 13, plus a spare if desired; each block is one shared net, not five isolated circuits |
| Vishay MRS25000C4701FCT00 resistors | 2 × 4.7 kΩ for SDA and SCL pull-ups |
| Vishay MRS25000C1002FCT00 resistors | 3 × 10 kΩ for reset/policy pull-downs and IRQ pull-up |
| Insulated 24 AWG copper wire | Short labeled runs, with an insulating base, restraints, covers, stripper and appropriate screwdrivers |
| [Adafruit 592 USB data cables](https://www.adafruit.com/product/592) | 4 × USB-A to micro-B, $2.95 each = $11.80; in stock; choose computer ends to match actual ports/hub |
| Computer USB connections | Four usable data connections with adequate power; a charging-only hub is insufficient. Existing hub/adapter inventory has not been established or priced |
| [SparkFun TOL-12966 meter](https://www.sparkfun.com/digital-multimeter-basic.html) | 1 if needed; $21.50, in stock; for continuity, resistance and low-voltage rail checks |

The resistor values come from the frozen MCP wiring. The contact schedule
keeps reset and policy pull-downs on the FPGA side of its removable connector.
IRQ gains its own pull-up; recorder channels 5/6 now observe IRQ/policy. Trial
host GP28 drives policy. It connects to the clock probe **only** during the
separate powered-off, isolated calibration rearrangement. The old EEPROM
GP28 and recorder contact schedule cannot be reused unchanged.

The priced boards, carriers, connectors, four USB cables and the listed FPGA
shipping total **$709.00 before the two header cables**, or **$717.00 including
the two conditional $4 ribbons**. This excludes junctions,
resistors, wire, base, tools, a hub/adapter, meter, header fitting, other shipping
and tax. A meter adds $21.50 if required. The delivered total is therefore higher;
the earlier $350–450 complete-fixture estimate does not apply to this connector
arrangement. The [connector schedule](../../../hardware/mcp23017-fixture/CONTACTS.md)
records the current header-cable offer separately.

An oscilloscope is not included in that subtotal. The three-Pico setup supports
the narrower functional experiment. An analog rise-time or precise electrical
timing qualification needs suitable measurement equipment; a Pico recorder and
multimeter alone cannot establish it. Access to equipment can be resolved
before making that stronger claim.

## Order and build sequence

1. Resolve the seller's fitted-header offer and board revision using the
   prepared inquiry. Stephen will send it himself; no supplier message has
   been sent by the assistant. This is a supplier assembly question, not a
   further competition question for Jane Street.
2. Select the matching FPGA cables and computer USB connections; review the
   delivered total before placing an order.
3. Inspect received labels, orientation and continuity, then verify supply
   rails with signal connectors isolated. Use the MCP contact schedule.
4. Follow the [MCP implementation guide](../../../demo/mcp23017-bringup/README.md)
   and the 14 labeled local kits. Complete isolated calibration, restore trial
   wiring, then collect declared cases in fresh directories and retain failures.

The FPGA, MCU firmware, trial definitions and their evidence have not changed
during this procurement review. Physical construction and measurements remain
ahead of us.
