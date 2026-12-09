# Solder-free EEPROM fixture: selected connector plan

September 29, 2026. The removable signal arrangement is now specified, with a
[contact schedule](../../../hardware/eeprom-fixture/CONTACTS.md) and
[machine-readable plan](../../../hardware/eeprom-fixture/connectors.json). It preserves
the existing logical harness, FPGA image and Pico firmware. Nothing has been
bought, connected or physically measured.

The [v3.1.8 review](ulx3s-v318-compatibility-review.md) supports selecting a
standard v3.1.8 ULX3S with the specified 85F FPGA. We no longer need to insist
on v3.1.7. **The outstanding supplier fact is the fitted GPIO-header assembly.**
Both J1/J2 footprints are marked “Leave empty” in the source; an assembled
board does not necessarily include those headers. Obtain a suitable fitted
offer before ordering the FPGA or its mating header cables.

## Selected arrangement

Each Pico H stays in an assembled Adafruit 5095 screw-terminal carrier. Short
wires connect that carrier to an enclosed female D-sub breakout. Its matching
male breakout connects to the central harness. The two halves mate directly;
no serial cable is needed. Each board has a different connector size, preventing
swaps between roles. Use printed terminal numbers, not visual left-to-right
positions. The recorder uses a **standard two-row 15-pin D-sub, not VGA**.

```mermaid
flowchart LR
    H["HOST Pico H + carrier"] --- DH["37-pin removable pair: 27 wires"]
    C["CONTROLLER Pico H + carrier"] --- DC["9-pin removable pair: 4 wires"]
    R["RECORDER Pico H + carrier"] --- DR["Two-row 15-pin pair: 8 wires"]
    F["ULX3S + fixed header adapters"] --- DF["25-pin removable pair: 24 wires"]
    DH --- J["Fixed labelled harness junctions"]
    DC --- J
    DR --- J
    DF --- J
    H -.- G["Separate fixed common ground"]
    C -.- G
    R -.- G
    F -.- G
    F --- P["10 kohm reset pull-down stays on FPGA side"]
    P --- G
```

This is a topology drawing, not a drill template. Secure carriers, adapters,
junctions and connector halves on an insulating base, with room to operate the
thumb screws and withdraw each plug without pulling wires. Keep ground wires
alongside the signal bundles where practical. Labels, strain relief and covers
remain necessary even with polarized connectors.

## Parts selection and cost

| Part | Quantity | Observed subtotal |
| --- | ---: | ---: |
| Adafruit 5095 assembled Pico terminal carrier | 3 | $74.85 |
| Winford BRKEAD37F-R + BRKEAD37M-T, HOST | One pair | $77.05 |
| Winford BRKEAD25F-R + BRKEAD25M-T, FPGA | One pair | $53.50 |
| Winford BRKEAD15F-R + BRKEAD15M-T, RECORDER | One pair | $37.45 |
| Winford BRKEAD9F-R + BRKEAD9M-T, CONTROLLER | One pair | $31.05 |
| Winford BRK2X20-L-FT passive FPGA header breakouts | 2, conditional on header choice | $72.80 |
| SparkFun CAB-13028, 40-conductor, 6-inch, 2.54 mm socket/socket ribbon | 2, **male-header option only** | $8.00 |
| WAGO 221-415 five-contact commoning connectors | 12 independent blocks; spare recommended | Price not checked |
| Vishay MRS25000C4701FCT00, 4.7 kΩ | 2 | Price not included |
| Vishay MRS25000C1002FCT00, 10 kΩ | 1 | Price not included |
| Insulated 24 AWG copper hookup wire, labels, base and wire restraints | As needed for short routes | Price not checked |

The connector/carrier/header-breakout selection totals **$346.70**. Two cables
add $8.00. Using the FPGA's previously observed $275 plus $8 US shipping gives
a **$637.70 partial subtotal**, before three Pico H boards, junctions, resistors,
USB cables/hub, meter, tools, base, other shipping and tax. The earlier $350–450
whole-fixture estimate is superseded for this selected architecture. This is
not a priced cart or spending authorization; header assembly may add cost.

The D-sub approach is an assembly convenience, not a competition requirement.
The [alternatives review](fixture-connector-research.md) includes a cheaper
prewired controller connector. A lower-cost complete fixture could be designed
if required; do not substitute connectors into the current contact schedule
without reviewing their mating and retention.

Primary sources: [Adafruit carrier](https://www.adafruit.com/product/5095),
[Winford DB37](https://www.winford.com/products/brkexd37.php),
[DB25](https://www.winford.com/products/brkexd25.php),
[two-row DB15](https://www.winford.com/products/brkexd15.php),
[DB9](https://www.winford.com/products/brkexd9.php),
[40-way breakout](https://www.winford.com/products/brk2x20.php),
[SparkFun cable](https://www.sparkfun.com/products/13028),
[WAGO family specifications](https://www.wago.com/gb/products/electrical-interconnections/splicing-connectors-221),
[Vishay resistor datasheet](https://www.vishay.com/docs/28724/mrs16m25.pdf).
Supplier stock is not reserved. The cable search result reports stock but is
older than the current carrier/connector results; recheck at order time.

### FPGA header branch

For **fitted male vertical 2×20, 2.54 mm headers**, two CAB-13028 socket/socket
cables can connect J1/J2 to the two passive Winford breakouts. Select their
orientation from the actual board and connector drawings, then continuity-map
each used named FPGA net to the numbered breakout terminal. The cable stripe
alone does not settle the ULX3S numbering convention. Inspect all unused power
terminals, cover them, and leave them unwired. The 40-way cables/adapters carry
otherwise unused board pins as far as those terminals; they are not all GPIO.

Keep this header assembly fixed and restrained during operation; use the DB25
for routine signal isolation. An unshrouded board header has no intrinsic
reversal/offset protection, so the inspected fixed installation must prevent
movement or accidental remating. If the offer has **female right-angle headers**,
the cable genders and mechanical clearance need a different checked arrangement.
Do not order socket/socket cables for that offer. Never substitute a Raspberry
Pi breakout with internally commoned power/ground pins for the passive Winford
board. A standard pin-by-pin cable does not authorize such a breakout substitution.

## Fixed junctions and resistor placement

Each WAGO 221-415 is **one electrical net: all five contacts are joined**. It is
not five isolated circuits. Use a separate labelled block for each row below,
one conductor per clamp. Unused openings remain empty.

| Block | Connections | Used contacts |
| --- | --- | ---: |
| REQUEST | HOST, FPGA, RECORDER request contacts | 3 |
| ACK | HOST, FPGA, RECORDER ACK contacts | 3 |
| RESET-HARNESS | HOST, FPGA disconnect, RECORDER reset contacts | 3 |
| PROBE | FPGA, HOST, RECORDER clock contacts | 3 |
| SDA | Four board contacts + one R_SDA lead | 5 |
| SCL | Four board contacts + one R_SCL lead | 5 |
| TRIGGER | HOST, CONTROLLER, RECORDER trigger contacts | 3 |
| DONE | CONTROLLER, HOST, RECORDER DONE contacts | 3 |
| PULLUP | HOST contact 27 + remaining leads of R_SDA/R_SCL | 3 |
| GROUND-GLOBAL | Three Pico physical-pin-3 grounds + FPGA ground branch | 4 |
| GROUND-FPGA, fixed beside FPGA | J1 ground, J2 ground, R_RESET, global ground branch | 4 |
| RESET-FPGA, fixed beside FPGA | FPGA reset input, board-side DB25 reset contact, R_RESET | 3 |

All other two-endpoint signals run directly between their corresponding
harness-side D-sub terminals. R_SDA/R_SCL remain at the harness; unplugging
HOST removes their supply feed. R_RESET remains on the FPGA side of the DB25;
unplugging FPGA must leave it attached to the actual FPGA reset input and ground.

The WAGO conductor range includes 24 AWG copper; strip 11 mm for that end.
Follow each other terminal manufacturer's separate strip-length guidance.
Vishay MRS25 has nominal 0.6 mm tinned-copper leads, within the WAGO nominal
solid-conductor range. Do not assume arbitrary thin resistor-kit leads fit.
Keep resistor bodies and exposed leads insulated and restrained; perform a
gentle retention check. These blocks are wired while unpowered and remain
fixed during routine isolation. Do not use their levers as live signal switches.

## Evidence and operating boundary

Run the logical checker with a fresh output filename:

```sh
python3 tools/check_fixture_connectors.py --output build/fixture-connectors-new/report.json
```

It checks every endpoint against the frozen harness, all **16 combinations of
signal-connector disconnection**, ground/resistor placement, and seven deliberate
mistakes including an omitted pull-up feed, moved reset resistor, missing probe,
swapped recorder channels and a VGA substitution. These are logical consistency
checks. They do not validate conductor contact, analogue leakage, physical fit,
hot-plug ratings or signal integrity, and do not authorize arbitrary powered
subsets. The [bench checklist](eeprom-bench-checklist.md) remains the operating
procedure: all signals isolated for power/programming changes; all boards
powered with intended images idle before reconnecting.

An independent primary-source review corrected the earlier generalization
about Pico input backfeeding. [Pico datasheet §4.2](https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf)
distinguishes ADC-capable GP26–29 from ordinary GP0–25. Our HOST uses GP26/27/28;
the controller and recorder use ordinary digital GPIOs. All-board isolation
is retained as a simple conservative fixture procedure, not as a claim that
every Pico GPIO has a reverse diode. A later simplified operating procedure
would need its own review.

The first bench objective remains functional bring-up and independently captured
digital transactions. An analogue I2C rise-time compliance claim would require
appropriate measurement equipment; the Pico digital recorder alone cannot
provide that measurement. Such a compliance claim is not needed to order the
selected components or to perform the narrower functional experiment.

## The supplier question to resolve next

Use the [prepared supplier request](ulx3s-supplier-question.md). The source audit
accepts standard v3.1.8, so the question can focus on the actual 85F unit, fitted
headers and delivery. A satisfactory reply lets us select the correct cable
branch and finish the order list. It does not require the seller to certify
our demonstration. No request has been sent.
