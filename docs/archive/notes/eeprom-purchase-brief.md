# Purchase brief: confirm the FPGA assembly first

Updated September 29, 2026. Select one **ULX3S with LFE5U-85F-6BG381C** and
**three non-wireless Raspberry Pi Pico H (RP2040)** boards. The saved FPGA
qualification targets v3.1.7; a separate
[source compatibility review](ulx3s-v318-compatibility-review.md) now supports
standard v3.1.8 as a purchase candidate. No physical qualification is reassigned
to that revision. The hardware demonstration is optional supporting evidence;
the competition demonstration already runs in simulation.

**Obtain the fitted-header offer before ordering the FPGA or its mating cables.**
The source review resolves the earlier v3.1.8 pin/power question. The listings
still do not promise the actual J1/J2 assembly, and the hardware source marks
those footprints “Leave empty.” A board sold assembled can therefore still
need header soldering. This is the remaining supplier-dependent detail.

Use the complete [prepared supplier request](ulx3s-supplier-question.md). In brief:

> Can you supply a standard v3.1.8 or v3.1.7 ULX3S with LFE5U-85F-6BG381C
> and both J1/J2 GPIO headers already soldered? Straight male 2×20, 2.54 mm
> headers are preferred; please describe any different fitted option and
> provide a current assembly photo. Please confirm the standard 3.3 V bank
> setting, total price including header fitting, and dispatch to the US.

No request has been sent. No purchase, reservation or board programming has
been performed. A seller reply or explicit product specification is needed;
software tests cannot determine what a seller will ship. The photographed
board must still be checked on arrival.

The [selected connector plan](eeprom-fixture-connectors.md) now specifies the
carriers, removable D-sub pairs, junctions and contact schedule. Once the header
offer resolves the FPGA cable branch, the intended materials are:

| Item | Quantity / selection |
| --- | --- |
| Confirmed compatible, assembled ULX3S 85F | 1; exact revision and headers above |
| Raspberry Pi Pico H | 3; RP2040, non-wireless, presoldered headers |
| USB data cables | 4 micro-B device cables; compatible computer/hub ends |
| USB ports / powered hub | Four usable data connections and adequate board power |
| Adafruit 5095 assembled Pico screw-terminal carriers | 3 |
| Enclosed removable D-sub pairs | HOST 37-pin; FPGA 25-pin; RECORDER standard two-row 15-pin; CONTROLLER 9-pin; exact Winford SKUs in connector plan |
| Passive FPGA header breakouts and 40-way cables | Two Winford BRK2X20-L-FT; cable genders conditional on fitted headers |
| Fixed junctions and short insulated 24 AWG copper wire | 12 WAGO 221-415 blocks; one named net per block, all five contacts common |
| SDA/SCL pull-ups | Two Vishay MRS25 4.7 kΩ resistors, selected for suitable nominal lead dimensions |
| FPGA reset pull-down | One Vishay MRS25 10 kΩ, retained on FPGA side of disconnect |
| Basic multimeter | Continuity and powered rail checks before signal mating |
| Assembly supplies | Insulating base, restraints, labels, wire stripper and small screwdrivers |

**The earlier $350–450 whole-fixture estimate is too low for this connector
selection.** The specified connectors/carriers, two header breakouts, two
candidate cables and FPGA at the earlier observed offer already total $637.70,
before Picos, other supplies, other shipping and tax. The linked plan gives
the calculation and a lower-cost alternative under consideration. This is a
partial subtotal, not a checked cart or spending authorization. Header assembly
may add cost. An arrangement requiring the user to solder remains outside
this plan.

The [wiring guide](../peripherals/eeprom-wiring-guide.md) and [bring-up instructions](../../../demo/eeprom-bringup/README.md)
cover isolation during stock-firmware startup, the FPGA SRAM image, host clock
capture, the seven trial cases and their acceptance records. Physical pin
orientation, voltage, USB behavior and timing remain measurements for the
actual boards. Neither a seller confirmation nor a passing local build replaces
them.
