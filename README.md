# Buscraft

**A four-engine ASIC for emulating peripherals and testing device drivers**

Stephen Ebert

Jane Street Protocol Emulator ASIC Competition

**I reconnected a simulated thermometer. Linux still said 0 °C.** One Buscraft engine played a DS1621 set to 28 °C. I opened both I²C wires for one read. Linux in QEMU reported zero. After I reconnected them, the driver returned its cached zero without touching either wire. The LM77 did the same at 32 °C. I changed both drivers to check for errors before updating the cache. With those changes Linux returned an error and went back to the sensor on retry.

- [Watch the GPIO counter when I reconnect the sensor](evidence/README.md#reconnecting-the-sensor)
- [See why three drivers reported −121 °C](evidence/README.md#one-missing-ack)
- [Watch the one-minute HX711 replay](docs/reviewer-start.md#one-minute-hx711-replay)
- [Try a fault in the offline playground](#try-it)
- [See how Buscraft meets the judging criteria](docs/judges-brief.md#judging-criteria)
- [Explore the source code](docs/repository-guide.md)

## One layout, different programs

Buscraft fits in 8 × 4 Tiny Tapeout tiles. Its [four engines](docs/current-hardware.md#follow-one-sensor-bit) run at 50 MHz. Each holds 512 instructions. They share eight protocol pins and 1 KiB of data SRAM. The results come from simulation, proofs and layout checks. I have no board or silicon measurements.

| Question | What I tested |
|---|---|
| Can all four answer at once? | [Microwire, SWD, 1-Wire and DALI](evidence/README.md#four-replies) drove their pins together for 219 clocks. I changed one request at a time. The other three buses matched the good run edge for edge in all four cases. |
| What fits in one engine? | I tried to overwrite a byte without re-enabling writes. The [138-word FRAM program](evidence/README.md#twelve-programs) kept the old byte. All 12 programs in this trial passed two sets of inputs drawn after hand-in. |
| Can three buses run at once? | [CAN, LIN and SMBus](docs/three-buses.md) ran together. Each rejected a bad request and answered the next valid one. All 18 unaffected waveforms matched their controls edge for edge. |
| Can a sensor fault disturb a serial transfer? | [Two engines emulated and checked a scale](experiments/build7/under_load/). The other two relayed SPI to UART. A stale reading raised one alarm without shifting a serial edge. |
| Can firmware answer an unseen request? | In the [eight-role draw](https://github.com/stephenebert/buscraft-asic/blob/0bb9f210380c25227e7efaac57ef1e2ea5d638b9/experiments/build7/receive_eight/README.md), 7 of 8 passed within the gate simulator’s time limit. Four replied on the bus and three reported decoded values on a separate pin. [Replay the trial](docs/receive-eight-replay.md). In an earlier draw, three fresh AI sessions wrote [I²C, native SD and MDIO responders](experiments/build7/reactive/) before the test data was drawn. |
| How far did USB and Ethernet get? | [Linux enumerated a low-speed USB device](experiments/build7/usb_device/) with prepared replies. The [10 Mbit/s receiver](experiments/build7/ethernet_rx/) checked spaced 64-byte Ethernet frames. |
| What carried over from the 6×4 design? | I reran selected sensor, interrupt and serial tests from the earlier layout, six Tiny Tapeout tiles wide and four high. The [historical replay guide](docs/historical-replays.md) links the original run records and explains which timing changed. |

## Try it

From a checkout, run `python3 -B evidence/verify.py` with Python 3.11 or later. It checks the [Linux, four-device and single-engine recordings](evidence/README.md#check-the-recordings) offline. To watch the Linux tests, extract [linux-evidence.zip](evidence/linux-evidence.zip?raw=true) and open `linux-evidence/demo/index.html` or `linux-evidence/demo/drivers.html`.

Extract `Buscraft-quick-review.zip` from the [review package](docs/current-release.md#get-the-review-package) and open `Buscraft-playground.html` in a browser. Click **Flip bit 7**. One engine raises an alarm while the other saves `E2` instead of `62`. If you have a checkout, open `demo/playground/index.html` with its [folder](demo/playground/) intact.

To check the quick-review recordings, run `python3 -B verify.py` in the extracted folder with Python 3.11 or later. On my machine this took about 12 seconds. Look for `Archived digital evidence checked` on the final `PASS` line.

To rerun the [Modbus simulation](examples/build7/README.md), use Python 3.11 or later and Icarus Verilog. Run these commands from the root of a fresh checkout.

~~~sh
python3 -B -m examples.build7.run --mhz 50 --counter-only --out build/short
python3 -B examples/build7/decode.py --counter-only build/short
~~~

Read the three `tx` fields in order. `"11030200ff39c7"` carries `00FF`, `""` means silence after a bad checksum, and `"11030201007817"` carries `0100` on retry. The bad request didn’t advance the counter.

## Check the design

`build7` identifies the 50 MHz submission. The top module in the [four RTL files](src/README.md) keeps its `flex6` suffix for compatibility. For new firmware, use the assembler on `main` with the `flex-quad-wide-v1` profile and [instruction reference](docs/isa.md). To reproduce the registered experiments, use the [tested checkout](docs/current-release.md#check-the-tagged-checkout).

| How I checked it | What the check covers |
|---|---|
| [Python model against RTL](test/build7_reference/) | The model and RTL agreed on 66,408 states across 256 generated programs. |
| [Engine and loader proof](test/build7_isa_proof/) | I checked one clock edge for all 65,536 instruction words and four loader reset routes. Simulation caught 224 of 298 planted edits, then 56 more in follow-up tests. |
| [Whole-chip proof](test/build7_whole/) | I checked the wiring and all 3,044 register bits outside SRAM for one clock edge, assuming matching memory responses. |
| [RTL-to-gate equivalence](results/build7/equivalence.json) | EQY and ABC matched the RTL to the routed logic with identical SRAM responses. Both caught a deliberate swap of two address bits. |
| [HX711 timing](experiments/build7/timing_audit/) | An 86.237 ns bound if the input is captured on the expected cycle. One more clock exceeds 100 ns. |
| [GDS and prechecks](docs/current-release.md#physical-implementation) | All ten official prechecks passed in [this repository’s Tiny Tapeout run](https://github.com/stephenebert/buscraft-asic/actions/runs/48229653967). [Compare its layout with the released GDS](docs/submission-provenance.md#verify-the-hosted-layout). |

I used AI for design, programming, testing, analysis, editing and review. Three fresh AI coding sessions wrote firmware for [30 transmit roles](experiments/build7/census/TASKS.md), including FlexRay, DMX512 and USB Power Delivery. Three new sessions extended the prepared-message tests to [one live byte per role](experiments/build7/live_data/). Ten roles used scaled time.

- [Reviewer guide](docs/reviewer-start.md)
- [Build and test](docs/build-and-bringup.md)
- [All documentation](docs/README.md)
- [License](LICENSE)
- [Third-party material](docs/third-party-materials.md)
