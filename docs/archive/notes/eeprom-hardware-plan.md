# A bounded physical EEPROM demonstration

> Historical record. Some paths below refer to files in the original engineering workspace. For the selected design, see the [reviewer guide](../../reviewer-start.md).

Plan dated September 27, 2026. **No hardware has been purchased or tested.**
The [ULX3S v3.1.7 preparation build](ulx3s-build-review.md) passes local
simulation, FPGA placement/routing and 20 MHz internal timing. The earlier
[Pico firmware preparation](eeprom-pico-preparation-review.md) supplies the
three roles and local model/RTL evidence. The completed
[bring-up preparation](eeprom-bringup-review.md) adds binary collection,
eight-channel measurement, a host clock-probe image, trace evaluation,
labelled case bundles and the [source-derived wiring guide](../peripherals/eeprom-wiring-guide.md).
At source `ac7747a`, all 114 local checks and all eleven firmware build targets
pass. These are software, synthetic/transport and cross-build results, not
observations from boards. The [purchase brief](eeprom-purchase-brief.md) still
requires confirmation of the shipped FPGA revision and fitted headers. This is optional
evidence for the [EEPROM demonstration](../../eeprom-breakpoint-review.md), not a new
architecture feature or a condition for finishing the competition submission.

The proposed setup is one **ULX3S 85F FPGA board and three Raspberry Pi Pico H
boards**: one local model/loader host, one I2C controller, and one passive digital
recorder. The third Pico is inexpensive independent acquisition, not another
participant in the transaction. We develop the software; the user plugs in,
checks and wires the boards using the finished diagram. No remote machine,
GPU, network service or FPGA vendor licence is required by this plan.

## Why this setup

The [ULX3S manufacturer](https://radiona.org/ulx3s/) documents 56 GPIO signals,
a 25 MHz oscillator and onboard USB programming. This leaves room for the
existing parallel interface without inventing a serial loader bridge. The
[board profile](../../../fpga/ulx3s/README.md) now generates 20 MHz, maps the v3.1.7
pins and guards the two EEPROM pads against driven-high output. Placement,
routing and internal timing pass; external electrical behavior remains unmeasured.

The [creator's sales page](https://www.crowdsupply.com/radiona/ulx3s) was observed
at **$275** for the 85F, plus $8 US shipping. Direct and cached stock indications
disagreed; do not treat that observation as a reservation or guaranteed ship
date. Neither the fitted header configuration nor the shipped PCB revision
was established. The [purchase audit](../peripherals/eeprom-wiring-guide.md#purchase-brief-and-unresolved-gate-checked-september-27-2026)
also found a creator's listing explicitly describing v3.1.8; that revision
has not been audited for our frozen v3.1.7 profile. The
[prepared confirmation request](eeprom-purchase-brief.md) identifies the exact
assembly facts needed before ordering. No request has been sent. A bare PCB
or loose headers is not a solder-free kit.

[Raspberry Pi's documentation](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html)
describes the RP2040-based Pico H, its presoldered headers, USB loading and 26
accessible GPIOs. Keeping RP2040 also lets us reuse the project's existing
Pico SDK/toolchain setup. [SparkFun's seller listing](https://www.sparkfun.com/raspberry-pi-pico-h.html)
currently shows $5.50 each and in stock; three are $16.50. Prices and stock are
observations on this date, not reservations. Recheck before ordering.

Allow roughly **$350–450 total**: about $300 for boards and the quoted FPGA
shipping, plus an estimated $50–150 for tax, other shipping, data-capable USB
cables/hub, a breadboard, jumpers, resistors and a basic multimeter if absent.
The accessory allowance is a planning estimate, not a quoted shopping cart.
It excludes an oscilloscope and any paid header assembly. Nothing is ordered
by this plan. If the assembled board cannot be obtained within that budget,
stop and revise the choice before spending.

The $79.95 [iCEBreaker](https://1bitsquared.com/products/icebreaker) is a credible
cheaper alternative, but its [documented 12 MHz source and 24 Pmod signals](https://docs.icebreaker-fpga.org/hardware/icebreaker/)
would require a more constrained clock/pin/header adaptation for this parallel
fixture. We are paying for straightforward access, not FPGA capacity. We should
not buy two competing FPGA boards.

## Keep USB outside the timed transaction

The existing [58-word program](../../../experiments/eeprom_breakpoint.py) arms
`LIMIT 1024` once: **262,144 clocks, or 13.1072 ms at 20 MHz**, including every
host hold and driver sleep. The current RTL experiment finishes within 6.074 ms
under its declared simulated controller/host timing. That is not a measured
Pico bound. The older SWD demonstration (`docs/hardware-demo.md`) uses a different
57-word program and 52.416 ms watchdog; its firmware is not a working EEPROM
adapter.

The Mac's collector opens only the explicitly named USB ports, sends one `?`
identity query to each, then arms recorder, controller and host in order. It
reads the results after completion and preserves failed acquisitions. It does not send
per-byte commands, run the model over USB, or ask a person to choose while SCL
is held. Both choices are separate runs with a policy selected before arming.
The local host performs comparison and bounded scripted delay at the actual
disagreement. No MicroPython, USB logging, allocation or terminal input belongs
in that armed path.

```mermaid
flowchart LR
    Mac["Personal Mac: build, load, collect"] -. USB before/after .-> H["Pico H: model and parallel loader"]
    Mac -. USB load .-> F["ULX3S: existing ASIC RTL + board wrapper"]
    Mac -. USB before/after .-> C["Pico H: controller and driver"]
    H -->|"parallel commands; reset"| F
    H -->|"start trigger"| C
    C <-->|"physical SDA/SCL"| F
    Bus["SDA/SCL taps"] --> H
    Bus --> R["Pico H: passive PIO/DMA recorder"]
    F -->|"1 MHz probe"| H
    F -->|"probe and ACK taps"| R
    H -->|"trigger, request and reset taps"| R
    C -->|"DONE"| H
    C -->|"DONE tap"| R
    R -. USB after capture .-> Mac
```

The diagram's taps refer to the same physical SDA/SCL pair. The controller's
hardware I2C unit is the bus controller; the FPGA is the only emulated target.
The model host and recorder only read those lines. No real EEPROM is needed
for this first physical test.

## Wiring roles and electrical requirements

The following is the **source-derived logical Pico allocation**. The completed
[wiring guide](../peripherals/eeprom-wiring-guide.md) gives all 24 FPGA signals, each Pico's
physical pin numbers, both ULX3S header conventions and the shared-net diagrams.
Its [machine-readable map and offline checks](../../../demo/eeprom-bringup/wiring.json)
agree with the pinned v3.1.7 source map. Before wiring, match the plan to the
actual connector and mounting side on the purchased board. ULX3S net names,
Pico GPIO numbers and physical header numbers are distinct; source checks do
not establish a real board's mating orientation or continuity.

| Connection | Pico assignment | FPGA or other endpoint |
| --- | --- | --- |
| Loader byte | Host GP0–GP7 | `loader_data[0:7]`, one-to-one |
| Request toggle | Host GP8 | `loader_request`; recorder GP5 input |
| Command bits | Host GP9, GP10 | `loader_command[0]`, `[1]` |
| Acknowledge | Host GP11, input | `loader_acknowledge`; recorder GP6 input |
| Readback/status | Host GP12–GP19, inputs | `status[0:7]`, one-to-one |
| Reset | Host GP20 | `reset_n`; recorder GP7 input; external 10 kΩ pull-down |
| Start trigger | Host GP21 | Controller GP2 and recorder GP2 inputs |
| Controller done | Controller GP3 | Host GP22 and recorder GP4 inputs |
| FPGA 1 MHz probe | Host GP28, permanent input | `clock_probe` / GN10 / B4; recorder GP3 input |
| SDA | Controller GP4 / I2C0 SDA | FPGA P0; host GP26 input; recorder GP0 input |
| SCL | Controller GP5 / I2C0 SCL | FPGA P1; host GP27 input; recorder GP1 input |
| Ground | GND on every board | One common ground network |

The FPGA wrapper ties enable high; P2 and P3 are unbonded with high receive
values. The complete harness uses 20 loader/status signals, reset, the probe
and two protocol signals. The host uses all 26 exposed GPIOs. Recorder GP0–GP7
are input-only, ordered SDA, SCL, trigger, probe, DONE, request, ACK and reset.
Preserve the
[bundled-data/ACK contract](programmable-io.md): data/command stable before the
request toggle and until the matching ACK; an ACK alone does not mean success.

Use **3.3 V logic throughout**. Verify the selected ULX3S GPIO banks are actually
configured for 3.3 V before connecting them; the board supports other bank
voltages. Add one external 4.7 kΩ pull-up from SDA to the designated **host Pico
3V3 OUT, physical pin 36**, and one from SCL to that same rail as the short-wire
starting configuration. That rail supplies only the two pull-ups.
Disable the Picos' weak internal bus pulls. The FPGA must only drive these
lines low or release them. The pull-ups are a starting value, not a measured
rise-time guarantee. Start at 100 kHz with short wiring.

Power boards through their USB inputs and join grounds; **do not join their
3.3 V regulator outputs or put USB's 5 V on a signal pin**. With the intended
FPGA image loaded, hold reset low until the boards are powered and the FPGA
clock is locked. This reset input cannot restrain unrelated stock flash logic.
Keep the signal harness isolated during initial SRAM loading and every FPGA
power cycle until the intended image is restored. Isolate signals before Pico
USB power removal or reprogramming, too; no powered board may drive an unpowered
input. Build/change wiring with power removed, and verify the actual arrangement
supports safe signal isolation before assembly. The reset pull-down protects
our configured engine; it is not a global disable for arbitrary FPGA images.

## Software preparation and remaining work

| Component | Completed preparation | Remaining physical/later work |
| --- | --- | --- |
| FPGA image | [Completed v3.1.7 preparation profile](../../../fpga/ulx3s/README.md), unchanged production RTL | Local digital tests, mapped pads, PLL, fit, internal timing and bitstream now pass. Match the purchased revision and inspect/measure the actual board before programming. Other revisions require their own verified profile. |
| Local host | [EEPROM C host and new startup wrappers](../../../demo/eeprom-bringup/README.md), unchanged Python reference and 58-word image; prior model/RTL checks pass | Measure capture age, service time, relative clock error and physical GPIO timing. The SWD orchestration is not reused as EEPROM logic. |
| Controller | [Hardware-I2C smoke transaction](../../../demo/eeprom-pico/CONTROLLER.md) with a query-aware startup wrapper; images compile | Actual SDK peripheral behavior remains untested. Later compile the six unchanged historical helper bodies with a reviewed RP2040 shim. Preserve hashes/licences and genuine return values. |
| Passive recorder and host probe | [Eight-channel recorder and separate host calibration](../../../demo/eeprom-bringup/measurement_CAPTURE.md), binary framing/decoder and synthetic rejection checks; images compile | Measure actual sampling, relative clock ratios, DMA/loss behavior and the predeclared phase allowance. The recorder drives no bus or observation channel. |
| Collection, evaluation and case packaging | [Bounded binary collector, seven-case matrix and labelled firmware bundles](../../../demo/eeprom-bringup/README.md); scripted/OS-PTY, synthetic trace, hash/notice and wiring checks pass | Use explicit actual ports and recorded image identities; acquire real traces, retain failures and apply the evaluator. Metadata and cross-builds do not verify flashed-device identity. |

The local model host uses hardware-timed PIO observations of STOP rather than
the later time when C notices a completed helper. The separate host-probe
image measures its sampling timebase relative to the FPGA's divided clock;
that procedure is implemented but has not run on boards. Models follow observed RX bytes and bus boundaries; knowing the
bounded request shape may choose a routine but must not fabricate model inputs.

The simulated launch guard is 256 core clocks (12.8 µs). Do not copy that number
into the Pico port without bounding timestamp uncertainty, GPIO/ACK handshakes,
the final RESUME command and the controller's remaining low phase. If freshness
cannot be established through the physical launch, abort and report it. The
preparation uses an explicit 4,000-cycle/200 us guard, subject to those measurements;
0.8 us word packing alone does not bound FIFO/DMA latency. The
2 ms programming timer continues during the hold. No silent timer freezing,
watchdog renewal or automatic refresh is part of this plan.

For the later driver stage, the controller uses a real monotonic local timer.
Its shim intentionally makes a requested 1 ms sleep last 5 ms, clearly labelled
as controlled schedule injection. This is not a claim that a real Zephyr
scheduler exhibited that delay. It must retain address 0x50, word 0x03, initial
0x35, written 0xCA and the 4 ms driver timeout. I2C write/read operations use
actual sampled acknowledgements and returned bytes; the shim maps real NACK
to the driver's error convention and must not implement another retry loop.
The [SDK I2C API](https://www.raspberrypi.com/documentation/pico-sdk/hardware.html#hardware_i2c)
supports bounded transfers and repeated START, but its timeout/error handling
and abort behavior have been inspected in the pinned SDK for the bounded smoke
controller. Physical checks and the historical-driver shim remain separate work.

All armed code runs locally in C with bounded waits; interrupts/USB work that
could disrupt host/controller service are excluded until the transaction is over.
The passive recorder keeps background USB interrupts enabled and rejects loss;
its actual DMA service behavior remains a measurement gate. Record
measured response-service and whole-case times later. Initial engineering
targets are under 100 µs for an ordinary host response and under 10 ms for a
successful/error driver invocation, leaving margin below 13.1072 ms. These are
acceptance targets, not achieved timings. The stale control waits 2.5 ms and
must abort. The separate stopped-host control suspends CPU service for 14 ms;
the unchanged watchdog must release the FPGA before the late host reset.
Its host log can therefore finish beyond 10 ms, while controller cleanup
retains its own 10 ms bound.

The new bring-up recorder samples eight inputs at a configured **10 Msamples/s
for 16 ms**, using a 160,000-byte static buffer. It includes the bus, trigger,
DONE, divided probe, request/ACK and reset. Its finite PIO counter stops without
CPU intervention and exports afterward; framing, CRC, loss and partial traces
are checked. The earlier two-channel 20 Msamples/s recorder remains preserved
for traceability but is not the bring-up collector's required recorder image.

The separate host-probe image samples **host GP28 at 20 Msamples/s for 1.6 ms**
into 4,000 bytes while commands/request/trigger remain low. It reasserts reset
after capture. Both records observe the FPGA's 1 MHz divided probe; the evaluator
checks their relative clock ratios and maps host timestamps into recorder time.
The declared timeline allowance is five probe periods plus 0.1% of elapsed time,
alongside the 200 us launch guard. These remain physical acceptance assumptions,
not measured MCU worst-case bounds or an externally calibrated second.

The trigger's level is sampled, but the PIO wait occurs before sample zero:
the rising edge has no captured prehistory and cannot be reconstructed exactly.
DONE is sampled and must agree with completion/reset ordering. Synthetic tests
exercise these rules and reject contradictory records. Actual clocks, PIO/DMA
contention and USB recovery remain unmeasured. Digital samples at 100 ns recorder
resolution do not measure analog rise times or certify a 300 ns setup/hold
requirement. A scope would be separate work if that claim were wanted.

## Preparation gate: spend no money yet

1. **Source preparation complete for v3.1.7/85F.** The board top, 25-to-20 MHz
   PLL, package/header map and local tools are pinned in the
   [board build](../../../fpga/ulx3s/README.md). The complete source-derived
   [harness guide](../peripherals/eeprom-wiring-guide.md) now supplies every contact and both
   numbering conventions. Actual mating orientation, header population and
   rail voltage still need inspection. A documented SRAM-only command uses pinned openFPGALoader v1.1.1;
   it has not been executed on hardware.
2. **FPGA build complete; physical validation pending.** The unchanged core
   passes 358 digital interface checks and routes with all 30 board pads
   accounted for. It meets the 20 MHz internal target; logs, resources and
   bitstream hashes are in the record (`results/ulx3s_eeprom_build.json`).
   External GPIO timing, analog PLL behavior and CDC/MTBF are not certified.
3. **Pico and bring-up software preparation complete.** Preserve the original
   eight-image [Pico review](eeprom-pico-preparation-review.md) and its C model/
   public-pin RTL checks. The new [bring-up review](eeprom-bringup-review.md)
   records 114 passing local checks and eleven cross-built targets from
   `ac7747a`, including the eight-channel recorder, probe image and stopped-host
   wrapper. Binary collection, trace evaluation and per-case packaging are
   implemented. Synthetic/PTY tests and cross-compilation do not establish MCU
   execution time or physical interoperability. The historical helpers are
   still a later controller stage.
4. **The purchase brief is concrete; assembly confirmation remains open.**
   The [seven-case matrix](../../../demo/eeprom-bringup/cases.json), measurement rules,
   wiring and [purchase questions](eeprom-purchase-brief.md) are ready. Confirm
   the actual shipped revision, soldered connectors, usable isolation arrangement,
   accessories and delivered price before spending. A different revision or
   soldering requirement needs a reviewed change. If measured host/guard timing
   fails later, preserve the failure rather than change the frozen evidence or
   silently relax the acceptance criteria.

## Hands-on stages and acceptance

**Stage 1: physical transport and breakpoint.** After the preparation gate, the
user inspects board labels/header population, loads each labelled Pico UF2 by
holding BOOTSEL while connecting USB, and follows the
[wiring guide](../peripherals/eeprom-wiring-guide.md) to build and continuity-check the harness
with power removed. The user checks powered rails with a multimeter while
signals remain isolated. The [bring-up instructions](../../../demo/eeprom-bringup/README.md)
provide the board-load, host calibration, case collection and evaluation commands,
including isolation across stock FPGA startup and host reprogramming. All three
Picos are reset before each one-shot trial. No soldering is assumed; a kit requiring it must be
resolved before purchase. Allow multiple guided bring-up sessions rather than
promising a plug-and-play afternoon.

First run with the controller disconnected: require correct loader ACK/status,
the divided 1 MHz probe consistent with the 20 MHz design, idle released pins
and reset/watchdog release. Perform the separate host calibration before trial
traffic. Then connect the controller and execute the seven declared one-byte
smoke cases: paired instant/busy, fixed instant/busy, busy without retry, stale
choice and stopped host. Require these observations:

- An independent digital trace decodes the write to 0x50/0x03 with 0xCA and its
  actual STOP, followed by the attempted read. No claim relies only on an LED.
- Before the disputed address ACK, SCL stays low and SDA stays released. The
  preselected instant/busy policies produce the corresponding ACK/NACK at
  that pending attempt, in separate runs with the same starting state.
- A hold that crosses programming completion rejects the obsolete choice and
  aborts; it does not report successful continuation. Reset and stopped-host
  controls release the FPGA's drive within the declared mechanism/bound. Bus
  recovery by the controller is recorded separately from releasing FPGA pins.
- Capture files and local logs agree; service-time targets hold. Repeating
  each small case ten times produces no unexplained trace or result mismatch.

This first result would establish physical interoperability of the breakpoint
mechanism. It would **not** yet be the historical-driver demonstration.

**Stage 2: exact helper bodies on the physical controller.** Replace only the
controller application with the pinned old/fixed helper builds. Require the
two driver versions with both selected interpretations, plus the four ordinary
fixed-model baselines. Old+busy must return the error after the controlled
delayed wake; fixed+busy must retry and read 0xCA; both instant cases must pass.
Add normal-sleep, stuck-busy, ready-before-read and stale-choice controls only
after the primary matrix works. Save trace-to-source associations and measured
timing, including any failures. Do not describe stage 2 as complete until the
native functions, physical bytes and error paths agree.

Keep the same 58-word image and single watchdog for the write/read invocation;
no reset between the write, disputed address and retry. A change needed for
physical operation gets its own reviewed profile and new evidence, never a
silent replacement of the existing results. Cross-compiling the isolated
functions does not constitute running a full Zephyr system.

Stop after this matrix. A physical Microchip EEPROM, a full RTOS port, interactive
human decisions, SWD inspection and arbitrary multi-byte traffic are separate
projects. The useful result here is smaller: a real controller communicating
through our unchanged programmable core, with the disagreement and its bounded
continuation visible on actual wires.
