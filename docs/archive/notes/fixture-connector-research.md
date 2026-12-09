# Fixture connector selection: September 29, 2026

**Select direct-mating, enclosed screw-terminal D-sub pairs for the removable
signal connections, and assembled screw-terminal carriers for the three Pico H
boards.** This is a concrete parts architecture, not an assembled or electrically
verified fixture. It requires no connector soldering or crimping. A wire stripper,
small screwdriver and continuity meter are still needed. The FPGA header adapter
remains conditional on the exact ULX3S assembly offered by the seller.

## Two architectures considered

| Architecture | Assessment |
| --- | --- |
| Enclosed male/female D-sub breakout pairs, directly mated, with short restrained wires on both sides | Recommended. One complete disconnect per board, shrouded asymmetric mating faces, numbered terminals and supplied strain relief. Different connector sizes prevent confusing board roles. No long serial cable or pin-crossing cable is needed. |
| Breakouts with detachable terminal rows, such as Winford BRKLD37F-RW-FT | Workable alternative, but its terminal rows disconnect separately and a host connection spans more than one row. We would need a separate restraint/keying scheme and additional adapter wiring. The selected host-size module alone is $51.15, so it does not offer a compelling simplification. |

The alternative's manufacturer specifies removable rows, 12–24 AWG terminals
and a feet-mounted version. Its D-sub port does not itself connect to a Pico;
it still needs an adapter or mating breakout. We have not qualified its row
offset protection. [Winford pluggable DB37 module](https://www.winford.com/products/brkld37.php).

A lower-cost controller-only candidate is the prewired **Adafruit 578** four-pin
JST-SM matched pair, listed at $1.50. Its four 22 AWG leads are 15 cm on each half.
It could replace the controller's four-contact D-sub path, but adds wire length
and changes the termination/layout plan. It is recorded as an alternative, not
silently substituted into the selected four-size architecture.
[Adafruit 578](https://www.adafruit.com/product/578).

## Selected components

Prices are the observed US-dollar unit offers, excluding shipping and tax.
Winford's pages say the items are normally stocked; that is not a confirmed
quantity reservation or dispatch date. Pico-carrier price/stock came from the
indexed official product page; direct page retrieval was unavailable.

| Role | Board-side female with jack screws | Harness-side male with thumb screws | Pair cost | Used contacts |
| --- | --- | --- | ---: | ---: |
| Host | BRKEAD37F-R, $37.45 | BRKEAD37M-T, $39.60 | $77.05 | 27 of 37 |
| FPGA | BRKEAD25F-R, $25.70 | BRKEAD25M-T, $27.80 | $53.50 | 24 of 25 |
| Recorder | BRKEAD15F-R, $17.65 | BRKEAD15M-T, $19.80 | $37.45 | 8 of 15 |
| Controller | BRKEAD9F-R, $14.45 | BRKEAD9M-T, $16.60 | $31.05 | 4 of 9 |

Use one of each listed part. Each is an assembled screw-terminal breakout in a
plastic enclosure. The `-R` and `-T` options have complementary securing
hardware; do not buy two jack-screw halves and expect them to fasten together.
These connectors carry our custom 3.3 V signals, not RS-232, VGA or parallel-port
electrical interfaces. No computer serial adapter belongs on them.

Manufacturer sources: [DB37](https://www.winford.com/products/brkexd37.php),
[DB25](https://www.winford.com/products/brkexd25.php),
[two-row DB15](https://www.winford.com/products/brkexd15.php),
[DB9](https://www.winford.com/products/brkexd9.php). The screw terminals accept
16–26 AWG wire. Use short 24 AWG insulated solid-core hookup wires, label both
ends, restrain the bundles and avoid repeatedly flexing the terminations.

Use **three Adafruit product 5095** screw-mount terminal carriers, **$24.95 each**.
Its official description provides socket headers for an already-headered Pico,
labelled terminals and a mounting base; no Pico is included. Its 12–28 AWG wire
range includes the selected 24 AWG wire. Do not substitute product 5096, which
the supplier marks no longer stocked, or a kit whose sockets need soldering.
Do not fit the loose auxiliary headers included for an unheadered Pico.
[Adafruit 5095](https://www.adafruit.com/product/5095),
[5096 status](https://www.adafruit.com/product/5096).

The four D-sub pairs total **$199.05**; the three carriers add **$74.85**, for
**$273.90**. If two Winford **BRK2X20-L-FT** passive 40-way header breakouts are
used on the FPGA side, their current $36.40 unit price adds **$72.80**. This makes
**$346.70 before the FPGA board, three Picos, header cables, resistors, junctions,
USB equipment, meter, mounting supplies, shipping or tax**. The old $350–450
complete-fixture allowance does not cover this architecture. The FPGA adapters
are conditional items, not an instruction to order them before checking the
board's fitted headers. [Winford 40-way breakout](https://www.winford.com/products/brk2x20.php).

## Electrical arrangement

Each Pico stays seated in its carrier, which stays fixed to the base. Short wires
join its selected terminals to the board-side D-sub half. The matching harness
half joins the central signal junctions. Normal isolation uses the D-sub mating
face, not removal of individual wires or extraction of a Pico.

The proposed assignments for the three Pico connectors are:

| Connector | Numbered contacts | Pico signals |
| --- | --- | --- |
| Host DB37 | 1–23 | GP0–GP22 in ascending order |
| Host DB37 | 24, 25, 26, 27 | GP26, GP27, GP28, 3V3 OUT respectively |
| Recorder DB15 | 1–8 | GP0–GP7 in ascending order |
| Controller DB9 | 1–4 | GP2–GP5 in ascending order |

Unused contacts and shield terminals remain unwired. The host's 3V3 OUT passes
through its connector before the two 4.7 kΩ pull-ups. Removing the host connector
therefore removes both that supply feed and every host signal. The controller
and recorder regulator outputs do not enter this harness. The FPGA connector
carries its 24 selected signals only. Use the integrated harness map for its
specific contact order; this note does not replace that map.

**Common ground has separate fixed wires to all boards and does not depend on
a signal connector or connector shell. The FPGA's 10 kΩ reset pull-down stays
on the FPGA side of its DB25 disconnect, connected to FPGA ground.** Removing
the FPGA signal connector must leave that resistor connected to its reset input.
The actual ULX3S header-to-breakout cables, their power contacts and their numbering
need a separate verified mapping. A Raspberry Pi 40-pin accessory is not a
generic passive 40-pin adapter: some tie grounds or power pins together.

## What the drawing review establishes

Manufacturer drawings were downloaded into ignored local research storage,
rendered and inspected. They show recessed/shrouded asymmetric D-sub faces,
complementary male/female contacts, matching enclosure heights and securing
hardware, terminal labels, bundle exits and strain-relief features. This supports
direct mating without a separate cable. It is not a physical fit test or a
contact-sequencing/hot-swap qualification. They also show that male and female
terminal placement and mating-face numbering must not be inferred by mirroring
one photograph.

The reviewed drawings are linked from the four manufacturer product pages:
DB37 revision A; DB25 revision A; DB15 revision B; DB9 revision B. The DB15 page
also warns that revision A/B inventory may overlap. Verify the shipped revision
against its drawing. The connector family/pin interface remains the selection;
use the matching shipped-revision layout when assembling it.

Arrival acceptance must check all of the following before powering the assembly:

- The Pico carriers have their female sockets and terminal blocks fitted; each
  Pico H aligns with the carrier's USB-end marking and correct numbered pins.
- Each D-sub pair mates fully, fastens without forcing, has accessible release
  space, and retains its wires without tension. Board carriers and loose
  enclosures must be mechanically secured to an insulating base.
- Continuity follows **terminal number to terminal number**, not visual left/right
  position. Check every populated contact, isolation from adjacent contacts,
  unused power contacts and shells, and each required group disconnect.
- With all signal connectors removed, common ground and the FPGA-side reset
  resistor remain connected. The host pull-up supply is disconnected.
- The integrated power-up procedure, bank-voltage check, stable-reset state and
  measured signal integrity still apply. Connector selection alone does not prove
  that the 1 MHz probe or I2C edges will meet the actual fixture's timing.

Raw vendor documents and local renders are research inputs only under
`build/fixture-connector-research-01/`. They are not added to the release archive
or claimed as project-authored drawings. No purchase or seller message was made.
