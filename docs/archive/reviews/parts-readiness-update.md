# Parts readiness: September 28, 2026

**September 29 follow-up:** the [v3.1.8 source review](../notes/ulx3s-v318-compatibility-review.md)
now supports that board revision as a purchase candidate. The
[selected connector plan](../notes/eeprom-fixture-connectors.md) provides exact components,
contact mapping and updated cost boundaries. The dated observations below are
preserved; the fitted FPGA header offer remains unresolved.

**The design is ready to proceed toward a physical demonstration. The complete
fixture is not yet a verified purchase list.** Two procurement details remain:
the exact assembled FPGA board offered for sale and a concrete removable
connector arrangement. Neither requires changing the project idea. This audit
made no purchase, contacted no seller and accessed no physical device.

## What the current primary listings establish

| Item | Confirmed today | Still missing |
| --- | --- | --- |
| Crowd Supply ULX3S 85F | Direct product page shows LFE5U-85F-6BG381C, in stock, US$275 plus US$8 US shipping | Shipped PCB revision, fitted J1/J2 headers, mounting/numbering convention, bank-voltage population and actual dispatch commitment |
| Intergalaktik ULX3S 85F on Lectronz | Explicit v3.1.8 and LFE5U-85F-6BG381C | Currently out of stock; page says it does not ship to the United States; no fitted-header promise |
| Raspberry Pi Pico H | Official documentation establishes RP2040, non-wireless and presoldered headers; three are specified by our fixture | A particular US seller's stock, price and delivery were not checked |

Sources: [Crowd Supply product](https://www.crowdsupply.com/radiona/ulx3s),
[manufacturer's Lectronz offer](https://lectronz.com/products/ulx3s-85f-v3-1-8),
[official Pico documentation](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html).
The search result for Crowd Supply showed a later ship date while the directly
opened page showed stock. Treat the live page as the observed offer, not a
delivery guarantee. US shipping here is the listing's stated destination/rate,
not an address-specific checkout quote. Tax and accessories are not included.

The [Radiona product page](https://radiona.org/ulx3s/) confirms the board family
and components, but does not establish the assembly of the unit that would
ship. A historical board photo or old batch announcement does not answer that
question. The existing $350–450 allowance remains a planning estimate.

## A newer revision is a workable review path

We should ask what revision ships now, rather than insist indefinitely on
v3.1.7. The manufacturer describes v3.1.8 as a six-layer revision with design
changes, including the OLED/SerDes connections; that warrants a bounded board
review. It does not establish incompatibility.
[Manufacturer's revision update](https://www.crowdsupply.com/radiona/ulx3s/updates/progress-towards-v3-1-8-and-announcing-the-ulx4m-campaign).

The Lectronz-linked design repository exposes a
[v3.1.8 source revision](https://github.com/ulx3s/ulx3s/tree/5a7ff5e47734ab576d0197d6e63bf518390ebda6).
Our new source probe compared that PCB with the frozen v3.1.7 design: **all 30
selected FPGA pad net labels and all 80 J1/J2 pad net labels match**. The two
relevant upstream constraint files are also byte-identical. This is promising
evidence for using v3.1.8 without a new interface design.

This probe compares labels, not copper connectivity or a manufactured unit.
Before approving v3.1.8, bind the offered assembly to its source revision and
review the selected nets' routing, bank power, clock/JTAG/startup behavior and
connector geometry/population. Then update the frozen board profile and its
wiring audit explicitly. The current profile remains qualified for v3.1.7;
the probe alone does not approve a v3.1.8 purchase or bitstream load.

## The remaining connector work is concrete

The [bench checklist](../notes/eeprom-bench-checklist.md) already requires a solder-free,
removable isolation arrangement. No exact parts or mechanical drawing have
been selected. Before calling this a complete kit, specify:

- The fitted FPGA header part/type and two matching connector assemblies,
  with board-side and mating-face numbering verified.
- A Pico H carrier/breakout and removable signal connector for each role,
  with enough contacts for its actual nets. The host uses all 26 exposed GPIOs
  and also needs its pull-up supply disconnected.
- Keying or physical restraints that prevent reversal and one-pin offsets;
  photographs/drawings showing accessible disconnects and clearances.
- A separate common-ground connection and the FPGA-side 10 kΩ reset resistor,
  which remain connected while signals are isolated. The host 3V3 pull-up feed
  belongs in its removable circuit.

Two 4.7 kΩ pull-ups, one 10 kΩ reset resistor, four micro-USB **data** cables,
adequate powered USB connections, a multimeter and labels remain required.
Cable computer-end types depend on the user's ports. Wire genders depend on
the confirmed connectors. Loose individual jumper leads do not by themselves
fulfill the checklist's grouped isolation requirement. Selecting these exact
mechanical parts is engineering work we can do before spending; an arrival
continuity/fit/voltage inspection is still necessary afterward.

## FPGA image and firmware binding

At the start of this audit, the bench checklist and FPGA README still named
`build/ulx3s-board-01/eeprom-ulx3s.bit`, linked to the historical synchronous-core
build. That image is preserved historical evidence, not the reset-qualified
image for the current production source.

The applicable saved image is
`build/reset-fpga-qualification-02/fpga-build/candidate-eeprom-ulx3s.bit`,
SHA-256 `5b9a7c0b214b76488caf51b83e3eed25ac502a87d63c6cea92a672256bb163f4`.
Its qualification report (`build/reset-fpga-qualification-02/report.json`)
has SHA-256
`fd3b61d75274e3aee107c74b18c0d862ac2b248832e8e7ab8667b5867e58e35c`.
Fresh hashes confirm current `src/project.v` is the qualified
`d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c` candidate;
the wrapper, PLL, board top, LPF, map, build/runtime files and reviewed Pico
host/probe sources also match. The image passed the original wrapper suite,
877-check extended startup suite and all ten build-report checks. The existing
Pico 5 µs wait covers the additional release edges under the qualified stable
clock/lock contract; physical lock/startup still needs observation.

**Correcting the documentation to this exact saved image does not require a
new digital flow.** It requires the applicable report/hash and loading command
to agree. Keep the SRAM-only `-b ulx3s -m` method, signal isolation and physical
checks. Do not overwrite old images/results or silently rebuild into their
directories. A different PCB profile still needs the review above.

All 60 current Pico build input files and all 44 saved firmware artifacts match
`build/eeprom-bringup-build-01/report.json`. Per-case bundles contain four Pico
image roles; they do not embed an FPGA bitstream identity. The bring-up README
already requires the FPGA hash to be recorded separately. Thus this image
correction does not require relabeling/rebuilding UF2s or modifying historical
case manifests. Preserve the separate FPGA hash, load command, loader version
and output alongside each trial's records.

## Prepared seller question (not sent)

> I am preparing a solder-free test fixture using a ULX3S 85F. What PCB revision
> and FPGA marking would ship to the United States now? Please identify the
> corresponding schematic/PCB revision. Are both J1/J2 GPIO headers already
> soldered, and what connector type, mounting side and mating-face pin numbering
> do they use? Please provide a current-unit photo and confirm that J1's banks
> are configured for 3.3 V. If the standard board has loose headers, is a
> preassembled option available? Please confirm dispatch timing and delivered
> price for that exact assembly. A documented v3.1.8 offer is welcome; we will
> review that revision before ordering.

The supporting records are under
`build/parts-readiness-20260928/`: source
URLs/hashes and license, the reproducible bounded PCB comparison, current FPGA
bindings and current Pico bindings. These are source and artifact checks; no
physical result is claimed.
