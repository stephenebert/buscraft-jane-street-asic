# ULX3S v3.1.8 compatibility for the EEPROM fixture

**v3.1.8 is a reasonable purchase candidate for this fixture.** The reviewed
source preserves the selected v3.1.7 electrical interface and connector
geometry. We do not need to insist on the older PCB revision or test a board
before buying it. For our solder-free assembly, the seller still needs to
identify the **LFE5U-85F-6BG381C** device and the fitted J1/J2 headers. This is a
conditional purchasing recommendation, not a claim that a physical board has
passed our tests.

Review date: September 29, 2026. No hardware was connected or programmed, and
no order or message was sent. Production RTL, the frozen v3.1.7 board profile,
and historical qualification records were not changed.

## Source and method

The comparison uses the manufacturer's
[v3.1.8 hardware source at `5a7ff5e`](https://github.com/ulx3s/ulx3s/tree/5a7ff5e47734ab576d0197d6e63bf518390ebda6)
and our existing
[v3.1.7 baseline at `cc1817d`](https://github.com/emard/ulx3s/tree/cc1817d28f9d111e109465ecef8577c49e9a100f).
The retained primary-source copies, hashes, original modified-MIT license,
comparison script and complete endpoint inventories are in
`build/ulx3s-v318-review-01/` (local build only).

The script parses the authored PCB pad/net assignments and compares **all
component-pad endpoints on each selected net**, not just the FPGA net labels.
It also checks all header pad assignments and geometry, power-ball assignments
against the CABGA381 pin table, programming connections and upstream constraint
files. Schematic text and component properties supply the assembly intent.
This is a source topology review: it does not solve actual copper connectivity,
run PCB DRC, verify impedance, or inspect the shipped unit.

To repeat the bounded comparison from the repository root:

```sh
python3 build/ulx3s-v318-review-01/review_sources.py
```

## Established facts and remaining checks

| Area | Established by the reviewed source | What the supplied unit still determines |
| --- | --- | --- |
| Selected interface | All **30 selected FPGA signals** have identical net labels and identical complete pad-endpoint sets. These are the 24 fixture signals plus clock, Wi-Fi enable, SDRAM clock/enable/select and shutdown. | Actual device marking, sound manufacture and correct mating. |
| Header mapping | All **80 J1/J2 pad/net assignments** match. Both 40-pin footprints have the same position, pitch, pad shapes, holes and normalized rotation; 270° and −90° describe the same orientation. | Fitted header type, mounting side, pin height, accessibility and mating clearance. |
| Numbering | The v3.1.8 GPIO schematic retains the female right-angle convention and the adjacent odd/even swap for male vertical headers. Pitch is 2.54 mm in both directions, with 20 positions per row. | The actual mating-face convention. Do not assume a ribbon stripe or a square pad establishes pin 1: source pads 3/4 are rectangular while pads 1/2 are oval. |
| Header population | Both J1/J2 schematic and PCB properties say **“Leave empty.”** A footprint does not establish that production boards ship with headers. | Seller confirmation that both headers are fitted, or a separately arranged soldering service. Loose supplied headers do not meet our solder-free plan. |
| Bank power | All **18 CABGA381 VCCIO pads** retain their supply assignments. J1 signals use banks 0/7 on `2V5_3V3`; SDA/SCL H18/H17 use bank 2 on fixed `+3V3`. | Actual resistor population and rail voltage before connecting Pico outputs. |
| Voltage selection | RV2 joins `+2V5` to `2V5_3V3` and is marked empty. RV3 joins `2V5_3V3` to `+3V3`, with value 0 and a fitted-part number. This preserves the intended 3.3 V default. | A modified or differently populated board could differ. Check the setting/measure the rail during arrival inspection; this need not be a pre-purchase laboratory test. |
| Oscillator | Y1 pad 3 connects to FPGA G2 on `CLK_25MHz`, unchanged. Y1 and the alternate oscillator part fields specify 25 MHz; the upstream constraint files are byte-identical. | Oscillator operation, PLL lock and the measured 1 MHz diagnostic probe. |
| USB and JTAG | US1 power and data endpoint sets, its 27 Ω series resistors, FT231XQ U6 pad assignments and all four JTAG endpoint sets match. US1's only pad-net text change is a renamed unused ID no-connect. | Working USB cable, factory FTDI setup, USB enumeration and successful SRAM loading. |
| Other active controls | J5 still drives `WIFI_EN` through the same R34/R35 network; F19/F20/P20 retain SDRAM clock, CKE and active-low CS; G16 retains shutdown with R13's 15 kΩ board pull-down. Our wrapper drives these 0/0/0/1/0 respectively. | Power-up/configuration behavior before our image is active, and correct observed behavior after load. |

Primary references: [GPIO schematic](https://github.com/ulx3s/ulx3s/blob/5a7ff5e47734ab576d0197d6e63bf518390ebda6/gpio.kicad_sch),
[power schematic](https://github.com/ulx3s/ulx3s/blob/5a7ff5e47734ab576d0197d6e63bf518390ebda6/power.kicad_sch),
[USB schematic](https://github.com/ulx3s/ulx3s/blob/5a7ff5e47734ab576d0197d6e63bf518390ebda6/usb.kicad_sch),
[PCB](https://github.com/ulx3s/ulx3s/blob/5a7ff5e47734ab576d0197d6e63bf518390ebda6/ulx3s.kicad_pcb),
[pin table](https://github.com/ulx3s/ulx3s/blob/5a7ff5e47734ab576d0197d6e63bf518390ebda6/doc/ECP5U85Pinout.csv),
[board manual](https://github.com/ulx3s/ulx3s/blob/5a7ff5e47734ab576d0197d6e63bf518390ebda6/doc/MANUAL.md).

The manual and generic BOM contain descriptions inherited from earlier
revisions, including an FT231XS description while this PCB identifies U6 as
FT231XQ. The explicit schematic/PCB assignment takes precedence for this
review. Other differences elsewhere on the board, including advertised
SerDes/OLED changes, are outside this fixture's selected nets; this review
does not approve unrelated peripherals or assert whole-board equivalence.

## Purchasing and bring-up decision

A standard, unmodified v3.1.8 board with the specified 85F device and confirmed
suitable fitted headers is acceptable to select for purchase once the complete
connector plan is resolved. A seller need not guarantee our demo or report a
Git commit hash. A revision description, device specification and a current
header photograph or assembly description are sufficient to identify the
intended product; any stated customization would need review.

The current source audit found no pin-assignment reason to change the saved
qualified image. Its FPGA SHA-256 remains
`5b9a7c0b214b76488caf51b83e3eed25ac502a87d63c6cea92a672256bb163f4`.
That image's existing evidence was produced against the v3.1.7 profile.
Before programming a v3.1.8 unit, record the actual revision/header convention
and explicitly bind the bench configuration to this review; do not silently
relabel the old profile or its reports.

Arrival inspection, rail measurement, isolated SRAM-only loading via US1,
clock/lock calibration and the existing deliberate-failure trials remain the
physical acceptance sequence in the
[bench checklist](eeprom-bench-checklist.md). Keep signals isolated while an
unknown stock image can be active, including after a power cycle. These are
normal bring-up steps after purchase, not demands for advance certainty about
hardware we do not yet own.
