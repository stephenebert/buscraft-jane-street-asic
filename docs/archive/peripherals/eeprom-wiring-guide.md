# EEPROM fixture wiring guide

September 29 follow-up: the [separate v3.1.8 source review](../notes/ulx3s-v318-compatibility-review.md)
supports that revision as a purchase candidate, and the
[connector plan](../notes/eeprom-fixture-connectors.md) now specifies the removable
arrangement. The v3.1.7 logical map and dated purchase observations below retain
their original scope; use the [updated purchase brief](../notes/eeprom-purchase-brief.md)
for the current supplier question and cost.

This is a **source-checked wiring plan, not a physically verified assembly**.
It targets **ULX3S v3.1.7 with LFE5U-85F-6BG381C** and three non-wireless
**Raspberry Pi Pico H (RP2040)** boards. The existing FPGA pin assignment and
58-word frontend are unchanged. The new bring-up recorder uses eight channels;
the earlier two-channel recorder firmware is not interchangeable with it.

The [machine-readable harness](../../../demo/eeprom-bringup/wiring.json) and
[offline audit](../../../demo/eeprom-bringup/test_wiring.py) describe the same plan.
No board has been purchased, inspected, connected or programmed for this guide.
The [bring-up preparation plan](eeprom-bringup-plan.md) separates these checks
from later physical acceptance.

## Read the labels before connecting anything

**ULX3S `GP0` is a board net name; host Pico `GP0` is a different chip's GPIO.**
They happen to connect for loader bit zero. Do not match labels by number:
ULX3S `GP18`, for example, connects to controller Pico `GP4`, host Pico `GP26`
and recorder Pico `GP0` on the SDA bus.

A Pico physical pin number is a third numbering system. With the Pico's
component side facing you and its micro-USB connector at the top, physical
pins 1–20 run down the left and 21–40 run up the right. Thus GP28 is physical
pin **34**, and physical pin **28 is ground**. Pico H uses the same signal
pinout as Pico, with headers already fitted. The pin table was checked against
Raspberry Pi's [official diagram at a pinned documentation revision](https://github.com/raspberrypi/documentation/blob/34dfb87309abda0c73e8cbc454f999fd8eaca73f/documentation/asciidoc/microcontrollers/pico-series/images/pico-pinout.svg)
and its [Pico H description](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html#raspberry-pi-pico-and-pico-h).

The two ULX3S number columns below are **alternative connector conventions**,
not two contacts to wire. Upstream numbers the schematic for female 90° angled
headers; its male vertical convention swaps adjacent odd/even numbers. Pick
the column only after inspecting the fitted connector and board side. The
[source warning](https://github.com/emard/ulx3s/blob/cc1817d28f9d111e109465ecef8577c49e9a100f/gpio.sch#L694-L696)
and [pinned FPGA map](../../../fpga/ulx3s/pin-map.json) define this translation.

The source PCB places J1's pin-1/2 power end nearest the GP/GN0 pair, and J2's
pin-1/2 power end nearest GP/GN14. These are orientation clues, not a verified
mating-face drawing. The inspected source footprint does not establish a unique
square-pad pin-1 marker. Do not infer pin 1 from a cable stripe, assumed triangle,
photo of another revision, or a view from the opposite board face. Actual board
markings, continuity and the connector manufacturer's numbering must agree
before a signal connector is mated.

## Connection diagram

This is a logical harness diagram, not a photograph or a physical placement
instruction. Bracketed ranges represent parallel wires, one wire per bit.
Together the two diagrams cover all 24 FPGA signals; the tables give every
individual contact. The FPGA probe is an output; both Pico taps remain inputs.

```mermaid
flowchart LR
    H["Host Pico H"]
    F["ULX3S v3.1.7 FPGA"]
    R["Recorder Pico H: inputs only"]
    C["Controller Pico H"]
    H -->|"GP0–7: loader_data[0–7], 8 wires"| F
    H -->|"GP9–10: loader_command[0–1], 2 wires"| F
    H -->|"GP8: loader_request"| F
    F -->|"loader_acknowledge: host GP11"| H
    F -->|"status[0–7]: host GP12–19, 8 wires"| H
    H -->|"GP20: reset_n"| F
    F -->|"clock_probe, 1 MHz: host GP28"| H
    H -->|"request tap: recorder GP5"| R
    F -->|"ACK tap: recorder GP6"| R
    H -->|"reset_n tap: recorder GP7"| R
    F -->|"probe tap: recorder GP3"| R
    H -->|"GP21 trigger: controller GP2"| C
    H -->|"trigger tap: recorder GP2"| R
    C -->|"GP3 DONE: host GP22"| H
    C -->|"DONE tap: recorder GP4"| R
```

```mermaid
flowchart LR
    P["Host physical 36: only designated 3V3 OUT"]
    RS["4.7 kΩ R_SDA"]
    RC["4.7 kΩ R_SCL"]
    SDA["SDA shared net"]
    SCL["SCL shared net"]
    F["FPGA: SDA H18 / SCL H17, open drain"]
    C["Controller: GP4 SDA / GP5 SCL, open drain"]
    H["Host: GP26 SDA / GP27 SCL, inputs"]
    R["Recorder: GP0 SDA / GP1 SCL, inputs"]
    N["reset_n: host GP20 + FPGA C4 + recorder GP7"]
    RD["10 kΩ R_RESET"]
    G["Common ground: all four boards"]
    P --- RS --- SDA
    P --- RC --- SCL
    SDA --- F
    SCL --- F
    SDA --- C
    SCL --- C
    SDA --- H
    SCL --- H
    SDA --- R
    SCL --- R
    N --- RD --- G
```

## All FPGA contacts

Use short, labelled jumper wires and a labelled junction strip/breadboard for
shared nets. A recorder tap branches from the same electrical net; it does not
sit in series or acknowledge transactions. All logic here is nominal 3.3 V.

### Loader data: eight wires

| Signal | Host Pico GPIO (physical pin) | ULX3S net / FPGA ball | Header | Female angled pin | Male vertical pin | Drive |
| --- | --- | --- | --- | ---: | ---: | --- |
| `loader_data[0]` | GP0 (1) | GP0 / B11 | J1 | 6 | 5 | Host → FPGA |
| `loader_data[1]` | GP1 (2) | GN0 / C11 | J1 | 5 | 6 | Host → FPGA |
| `loader_data[2]` | GP2 (4) | GP1 / A10 | J1 | 8 | 7 | Host → FPGA |
| `loader_data[3]` | GP3 (5) | GN1 / A11 | J1 | 7 | 8 | Host → FPGA |
| `loader_data[4]` | GP4 (6) | GP2 / A9 | J1 | 10 | 9 | Host → FPGA |
| `loader_data[5]` | GP5 (7) | GN2 / B10 | J1 | 9 | 10 | Host → FPGA |
| `loader_data[6]` | GP6 (9) | GP3 / B9 | J1 | 12 | 11 | Host → FPGA |
| `loader_data[7]` | GP7 (10) | GN3 / C10 | J1 | 11 | 12 | Host → FPGA |

### Loader control, status, reset and clock: fourteen wires

| Signal | Host Pico GPIO (physical pin) | ULX3S net / FPGA ball | Header | Female angled pin | Male vertical pin | Drive |
| --- | --- | --- | --- | ---: | ---: | --- |
| `loader_request` | GP8 (11) | GP4 / A7 | J1 | 14 | 13 | Host → FPGA |
| `loader_command[0]` | GP9 (12) | GN4 / A8 | J1 | 13 | 14 | Host → FPGA |
| `loader_command[1]` | GP10 (14) | GP5 / C8 | J1 | 16 | 15 | Host → FPGA |
| `loader_acknowledge` | GP11 (15) | GN5 / B8 | J1 | 15 | 16 | FPGA → input taps |
| `status[0]` | GP12 (16) | GP6 / C6 | J1 | 18 | 17 | FPGA → input taps |
| `status[1]` | GP13 (17) | GN6 / C7 | J1 | 17 | 18 | FPGA → input taps |
| `status[2]` | GP14 (19) | GP7 / A6 | J1 | 24 | 23 | FPGA → input taps |
| `status[3]` | GP15 (20) | GN7 / B6 | J1 | 23 | 24 | FPGA → input taps |
| `status[4]` | GP16 (21) | GP8 / A4 | J1 | 26 | 25 | FPGA → input taps |
| `status[5]` | GP17 (22) | GN8 / A5 | J1 | 25 | 26 | FPGA → input taps |
| `status[6]` | GP18 (24) | GP9 / A2 | J1 | 28 | 27 | FPGA → input taps |
| `status[7]` | GP19 (25) | GN9 / B1 | J1 | 27 | 28 | FPGA → input taps |
| `reset_n` | GP20 (26) | GP10 / C4 | J1 | 30 | 29 | Host → FPGA |
| `clock_probe` | GP28 (34) | GN10 / B4 | J1 | 29 | 30 | FPGA → input taps |

`clock_probe` is the divided 1 MHz diagnostic output from the unchanged FPGA
wrapper. Host GP28 remains permanently an **input**, including in the separate
host-clock calibration image. GP28 is not a spare output or a service marker.

### I2C: two wires, with two passive input taps each

| Signal | Host Pico GPIO (physical pin) | ULX3S net / FPGA ball | Header | Female angled pin | Male vertical pin | Drive |
| --- | --- | --- | --- | ---: | ---: | --- |
| `sda` | GP26 (31) | GP18 / H18 | J2 | 14 | 13 | Open drain; host input |
| `scl` | GP27 (32) | GN18 / H17 | J2 | 13 | 14 | Open drain; host input |

| Shared net | Controller Pico | Host Pico input | Recorder Pico input | Pull-up |
| --- | --- | --- | --- | --- |
| SDA | GP4, physical 6; open drain | GP26, physical 31 | GP0, physical 1 | 4.7 kΩ to host physical 36 |
| SCL | GP5, physical 7; open drain | GP27, physical 32 | GP1, physical 2 | 4.7 kΩ to host physical 36 |

The controller uses hardware I2C0 at 100 kHz. Disable internal bus pulls on the
Picos. Neither SDA nor SCL may be configured as a push-pull high output. The
external pull-ups and reset pull-down are our fixture choices; their suitability
still needs measured rise-time and voltage checks on the actual wiring.

## Pico-only coordination and recorder channels

| Net | Driver | Other endpoint | Recorder input |
| --- | --- | --- | --- |
| Trigger | Host GP21, physical 27 | Controller GP2, physical 4 | GP2, physical 4 |
| DONE | Controller GP3, physical 5 | Host GP22, physical 29 | GP4, physical 6 |
| FPGA 1 MHz probe | FPGA GN10/B4 (table above) | Host GP28, physical 34 | GP3, physical 5 |
| Loader request tap | Host GP8, physical 11 | FPGA GP4/A7 | GP5, physical 7 |
| Loader ACK tap | FPGA GN5/B8 | Host GP11, physical 15 | GP6, physical 9 |
| Reset tap | Host GP20, physical 26 | FPGA GP10/C4 | GP7, physical 10 |

The recorder's sample bits are fixed in this order:

| Sample bit / recorder GPIO | Pico physical pin | Observed net |
| --- | ---: | --- |
| 0 / GP0 | 1 | SDA |
| 1 / GP1 | 2 | SCL |
| 2 / GP2 | 4 | Trigger |
| 3 / GP3 | 5 | FPGA clock probe |
| 4 / GP4 | 6 | Controller DONE |
| 5 / GP5 | 7 | Loader request |
| 6 / GP6 | 9 | Loader ACK |
| 7 / GP7 | 10 | reset_n |

All eight recorder GPIOs are inputs with pulls disabled. The planned capture is
nominally 10 Msps for 16 ms. Its trigger wait precedes sample zero: a high first
trigger sample is not a recorded rising edge with prehistory. DONE means the
controller finished, including failures; it does not establish a passing case.
Clock calibration and decoded wire evidence remain separate acceptance checks.

The host uses all 26 exposed GPIOs: GP0–22 and GP26–28. GP23, GP24 and GP29 are
not exposed general-purpose header signals; GP25 drives the onboard LED. None
belongs in this harness. Controller and recorder unused GPIOs stay unconnected.

## Ground and power: one pull-up supply, separate board regulators

| Connection | Exact contacts |
| --- | --- |
| Common ground | Host physical 3; controller physical 3; recorder physical 3; ULX3S J1 female 3 **or** male 4; ULX3S J2 female 3 **or** male 4 |
| Designated bus pull-up rail | Host Pico **3V3 OUT**, physical **36**, feeding only R_SDA and R_SCL |
| R_SDA | 4.7 kΩ from designated rail to SDA |
| R_SCL | 4.7 kΩ from designated rail to SCL |
| R_RESET | 10 kΩ from reset_n to common ground |
| Board power | Each Pico through its own micro-USB data cable; ULX3S through **US1** FT231X/JTAG micro-USB |

The prohibition on 5 V connections applies to jumper wiring; normal USB cables
supply their boards through the intended USB power inputs. Do **not** join
Pico regulator outputs to one another or to the FPGA board's power outputs.
Do not connect Pico physical 39 (VSYS), 40 (VBUS), 37 (3V3_EN), 35 (ADC_VREF),
or 30 (RUN) to this harness. Leave controller/recorder 3V3 OUT unconnected.
No other ULX3S power pin is used: J2's 39/40 pair is **5 V**, not a signal pair.
The [Pico power-pin description](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html#pin-functions)
and [ULX3S manual](https://github.com/emard/ulx3s/blob/cc1817d28f9d111e109465ecef8577c49e9a100f/doc/MANUAL.md#L46-L65)
are the primary references.

J1's FPGA banks 0/7 use the selectable `2V5_3V3` supply. The pinned design fits
RV3 (zero ohms to 3.3 V) and leaves RV2 (2.5 V selection) empty; **measure the
actual assembly at 3.3 V before driving it from a Pico**. SDA/SCL use fixed
3.3 V bank 2. This assignment avoids the ESP32-shared GP/GN11–13 and ADC-shared
GP/GN14–17. See the [pinned power schematic](https://github.com/emard/ulx3s/blob/cc1817d28f9d111e109465ecef8577c49e9a100f/power.sch#L2923-L2978).

## Hands-on checks after the purchase gate closes

1. Label the three Picos **HOST**, **CONTROLLER**, and **RECORDER**. Match their
   flashed image identities to the bring-up case before arming anything. Confirm
   Pico H/RP2040 and ULX3S PCB/chip markings against this guide; photograph both
   sides and the actual header mating faces for the record.
2. With power removed, verify fitted header orientation and mark the chosen
   numbering convention on a printed matrix. Build and continuity-check the
   harness off the boards: check each endpoint, isolation from neighbouring
   contacts, resistor values, common ground and absence of regulator-to-regulator
   or 5 V jumpers. Keep the FPGA signal connector isolated during initial loading.
3. Power each board through its intended USB input, with signal connectors still
   isolated. Measure the local 3.3 V rails and the ULX3S J1 bank supply against
   ground; confirm the pull-up supply and reset network. Do not use continuity
   or resistance mode on powered circuits.
4. Follow the [volatile programming instructions](../../../fpga/ulx3s/README.md#later-volatile-programming-and-first-power-up)
   with the FPGA signal harness isolated. Existing flash can boot unrelated
   logic, and this design's `reset_n` input cannot control an unrelated bitstream.
   Power cycling erases the volatile load and requires this isolation/loading
   stage again. Final interconnection must keep every connected device powered,
   common ground established and the intended images idle; do not move loose
   signal wires on live boards or drive unpowered inputs.
5. Before controller traffic, verify held-reset status/ACK, the reset release,
   idle-high SDA/SCL, the probe period, and correct trigger/DONE observations.
   Run the separate host probe calibration and then the reviewed one-shot cases.
   Preserve raw capture plus host/controller records, including failures.

This is a source-level connection checklist. The measured bring-up procedure
must resolve the actual connector arrangement and safe isolation method before
use; the drawing does not certify an uninspected physical fixture. No USB device
is opened by the offline audit below.

```sh
.venv/bin/python demo/eeprom-bringup/test_wiring.py   --output build/eeprom-wiring-audit-new/report.json
```

The audit checks pinned FPGA map/source-manifest hashes; Pico GPIO/physical-pin
mapping; all 24 FPGA contacts and both numbering conventions; all required Pico
endpoints; recorder order; direction conflicts; one pull-up rail; the three
resistors; and deliberate miswiring mutations. It cannot measure continuity,
voltage, pull-up rise time, USB power sequencing or firmware pad configuration.
The Pico source hash records the inspected official diagram; the offline test
does not download that diagram or independently derive it again.

## Purchase brief and unresolved gate: checked September 27, 2026

The intended fixture needs one matching ULX3S-85F, three Pico H boards with
headers, four USB data cables and enough powered USB ports, two 4.7 kΩ resistors,
one 10 kΩ resistor, short jumper leads matched to the confirmed connectors,
a junction strip/breadboard and a multimeter. These are requirements, not an
order; no items have been purchased.

The current [Crowd Supply 85F listing](https://www.crowdsupply.com/radiona/ulx3s)
names the required FPGA part and displays **US$275 plus US$8 US shipping**.
Its directly opened page showed stock while a search snapshot showed a future
ship date, so availability must be checked again. Crucially, the listing does
not guarantee the PCB revision or fitted J1/J2 headers. The manufacturer's
[2020 header update](https://www.crowdsupply.com/radiona/ulx3s/updates/thanking-you-and-announcing-our-first-stretch-goal)
said the supplied right-angle female headers would be **unsoldered**. That
historical statement does not establish the current assembly; it prevents
assuming that a board photo means a solderless setup.

The [2021 update](https://www.crowdsupply.com/radiona/ulx3s/updates/new-v3-1-7-batch-arriving)
describes a v3.1.7 batch, and the [2023 update](https://www.crowdsupply.com/radiona/ulx3s/updates/progress-towards-v3-1-8-and-announcing-the-ulx4m-campaign)
describes v3.1.8. Neither identifies today's shipped lot. Intergalaktik's own
[Lectronz product](https://lectronz.com/products/ulx3s-85f-v3-1-8) explicitly says
**v3.1.8**, was out of stock and marked unavailable for shipping to the United
States when checked; it also does not promise soldered GPIO headers. Our frozen
v3.1.7 profile has **not** been audited as compatible with v3.1.8.

No compatible, currently available **assembled-header v3.1.7** offer was
established in this bounded primary-source review. We can finish software and
source-derived documentation before spending; a purchase recommendation still
needs these specific facts from the actual offer:

- Does the shipped board carry **PCB v3.1.7** and **LFE5U-85F-6BG381C**?
- Are **both J1 and J2** already soldered? Which connector type, board side and
  mating orientation are supplied? Can the current lot be identified in photos?
- Are the J1 banks configured for **3.3 V** (RV3 fitted, RV2 absent)?
- What is the actual stock/ship date, total delivered price and destination
  availability for that confirmed assembly?

These are prepared verification questions; nobody has been contacted. A supplied
v3.1.8 board, loose headers or an undocumented lot requires a separately reviewed
hardware/assembly decision before purchase, not a silent substitution. With no
soldering experience assumed, unresolved header assembly is a practical blocker.

## Source identity

The ULX3S hardware commit is
`cc1817d28f9d111e109465ecef8577c49e9a100f` (v3.1.7). The existing
[board source manifest](../../../fpga/ulx3s/board-sources.json) hashes its schematic,
PCB, manual and constraints. The Pico diagram is from Raspberry Pi documentation
commit `34dfb87309abda0c73e8cbc454f999fd8eaca73f`, SHA-256
`46975d5ffc71c6737225ad6f3b675e3653fb49e21c4d5eaad24c2d5c8b8c7adc`.
The JSON records these references and the local FPGA-map hash. Wiring choices,
resistors and role allocation are our fixture design; connector and board facts
come from those primary sources. No manufacturer endorsement is implied.
