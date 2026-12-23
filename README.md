# Buscraft

**A four-engine ASIC for emulating peripherals and testing device drivers**

Stephen Ebert · Jane Street Protocol Emulator ASIC Competition

[Judging criteria](docs/judges-brief.md#judging-criteria) · [Source map](docs/repository-guide.md)

One Buscraft engine played a DS1621 temperature sensor for Linux. I set it to 28 °C and disconnected both simulated I²C wires for one read. Linux reported 0 °C. **I reconnected the wires and got 0 °C again.**

Linux made no GPIO calls on that read. The driver had cached the zero. I [changed the driver](evidence/README.md#reconnecting-the-sensor) to check for errors before updating the cache. This time it went back to the sensor and got 28 °C.

## Check the recordings

From the repository root, run this with Python 3.11 or later. It uses only the standard library and the recordings in this checkout.

~~~sh
python3 -B evidence/verify.py
~~~

The [offline check](evidence/README.md#check-the-recordings) rejects deliberately altered copies of the recordings. Look for this final line.

~~~text
PASS  Linux, four concurrent replies and twelve single-engine programs.
~~~

If you run one thing, run that. Everything below is optional.

[Try a fault in your browser](#try-it) · [Run a fresh RTL simulation](#run-the-modbus-example) · [Check the design](#check-the-design)

## One layout, different programs

Buscraft fits in 8 × 4 Tiny Tapeout tiles. The chip is [929 lines of Verilog in four files](src/README.md). Its [four engines](docs/current-hardware.md#follow-one-sensor-bit) run at 50 MHz. Each holds 512 instructions. They share eight protocol pins and 1 KiB of data SRAM. The results come from simulation, proofs and layout checks. I have no board or silicon measurements.

| Question | What I tested |
|---|---|
| What if only one acknowledgement is missing? | In a [separate test of 27 Linux drivers](evidence/README.md#one-missing-ack), 21 returned the error. Six returned numbers, including three that reported −121 °C. [Could Buscraft tell which drivers I had fixed?](experiments/which-driver/) |
| Would the checker work on other drivers? | A public draw [picked 12 of 24 more I²C temperature drivers](experiments/twelve-drivers/). Eleven passed. The same checker caught all 33 faulty samples and stayed quiet on 121 good ones. I counted the missing LTC2991 reading as a failure. |
| Did mainline Linux still give me temperatures after a missed ACK? | [Six drivers I picked and two from the draw](experiments/linux-mainline/) gave me the same readings as before. I did find a difference when I waited a second after reconnecting the DS1621. |
| Where would the first wrong bit appear? | I changed one instruction bit in the [SD checksum program](experiments/sd-block/). My interpreter predicted that all 512 data bytes would match and the second CRC bit would differ. [Check the prediction](experiments/sd-block/#reproduce) with Python. |
| Can all four answer at once? | [Microwire, SWD, 1-Wire and DALI](evidence/README.md#four-replies) drove their pins together for 219 clocks (4.38 µs). I changed one request at a time. The other three buses matched the good run edge for edge in all four cases. |
| Can I reload one engine while the other three run? | I [switched engine 0 from I²C to Modbus](experiments/live-reload/) at 64 different start times. The other six pins matched the run without a reload at every clock. |
| What fits in one engine? | I tried to overwrite a byte without re-enabling writes. The [138-word FRAM program](evidence/README.md#twelve-programs) kept the old byte. All 12 programs in this trial passed two sets of inputs drawn after hand-in. |
| Can three buses run at once? | [CAN, LIN and SMBus](docs/three-buses.md) ran together. Each rejected a bad request and answered the next valid one. All 18 unaffected waveforms matched their controls edge for edge. |
| Can a sensor fault disturb a serial transfer? | [Two engines emulated and checked an HX711](experiments/build7/under_load/). The other two relayed SPI to UART. A stale reading raised one alarm without shifting a serial edge. [Watch the separate Linux replay](docs/reviewer-start.md#one-minute-hx711-replay). |
| Can firmware answer an unseen request? | In the [eight-role draw](https://github.com/stephenebert/buscraft-jane-street-asic/blob/0bb9f210380c25227e7efaac57ef1e2ea5d638b9/experiments/build7/receive_eight/README.md), 7 of 8 passed within the gate simulator’s time limit. Four replied on the bus and three reported decoded values on a separate pin. [Replay the trial](docs/receive-eight-replay.md). In a [separate test with simulated wire delays](experiments/eight-timing/observations/), all eight programs met their deadlines at the fast, typical and slow corners. In an earlier draw, three fresh AI sessions wrote [I²C, native SD and MDIO responders](experiments/build7/reactive/) before the test data was drawn. |
| How far did USB and Ethernet get? | [Linux enumerated a low-speed USB device](experiments/build7/usb_device/) with prepared replies. The [Ethernet receiver](experiments/ethernet-burst/) accepted spaced frames but mixed bytes from two frames at the minimum gap. |
| What carried over from the 6×4 design? | I reran selected sensor, interrupt and serial tests from the earlier layout, six Tiny Tapeout tiles wide and four high. The [historical replay guide](docs/historical-replays.md) links the original run records and explains which timing changed. |

### A bit arrived 412 ps late

Reader B was supposed to get `C2CFEE`. It read `42CFEE` instead. At 100 ns it was still looking at a zero. I [exchanged the engines on A and B](experiments/reader-assignment/), left the pins alone and got the one back in 80.298 ns. In that slow-corner simulation I had allowed 22 ns for the trip back. All four assignments passed at 10 and 20 ns.

[Which engine would you choose?](experiments/pin-deadlines/) Try the same question with a JTAG register. The last command below checks predictions for JTAG and Microwire and replays an SPI checksum that missed setup.

~~~sh
python3 -B experiments/reader-assignment/verify.py
python3 -B experiments/pin-deadlines/deadline.py jtag --corner slow --phase-ps 18500
python3 -B experiments/pin-deadlines/verify.py
~~~

## Try it

**Reconnect the thermometer.** Extract [linux-evidence.zip](evidence/linux-evidence.zip?raw=true) and open `linux-evidence/demo/index.html` locally. Select **Reconnect**, then **Local patch**. Try **Genuine 0 °C** to see the two zero bytes on the wire. Open `linux-evidence/demo/drivers.html` for the 27-driver test.

**Flip a bit.** In your checkout, open `demo/playground/index.html` with its [folder](demo/playground/) intact. Click **Flip bit 7**. Engine 0 raises an alarm while engine 1 saves `E2` instead of `62`. You can edit the programs and step through the software model one clock at a time.

## Can it work out what to emulate?

I gave Buscraft a mystery SPI device and let myself flip one bit in a reply. **[Which byte would you send again?](experiments/four-questions/)** Open `experiments/four-questions/index.html` locally to try it. After I disconnected the device, Buscraft answered all 256 inputs over SPI. I changed one program, tried them in reverse order over I²C and got the same answers.

Sometimes the wires don't tell you enough. [Two Linux drivers](experiments/which-sensor/) asked identical questions and needed different answers 87.12 µs before I could tell them apart. And sometimes the answer comes too late. [Could three engines keep up with four HX711 readers?](experiments/four-readers/)

## Run the Modbus example

The [199-word program](examples/build7/modbus.py) answers a [testbench](examples/build7/modbus_tb.sv) over two pins. Run the [simulation](examples/build7/README.md) and [decoder](examples/build7/decode.py) with Python 3.11 or later and Icarus Verilog. Start at the repository root and use a new output directory each time.

~~~sh
python3 -B -m examples.build7.run --mhz 50 --counter-only --out build/short
python3 -B examples/build7/decode.py --counter-only build/short
~~~

Read the three `tx` fields in order. `"11030200ff39c7"` carries `00FF`, `""` means silence after a bad checksum, and `"11030201007817"` carries `0100` on retry. The bad request didn’t advance the counter.

## Check the design

**Timing correction.** My Icarus build could [drop the delay on an internal wire](experiments/wire-delay/) while still applying cell delays. At 2.632 MHz the original CRC program missed setup twice in 48 requests with the wires included. The earlier run had six misses. The [timing record](experiments/timing-runs/) separates the reruns from the older tests. I use those older tests for cell delays only. Static timing, RTL and functional gates are independent of this simulator issue.

`build7` identifies the 50 MHz submission. The top module in the [four RTL files](src/README.md) keeps its `flex6` suffix for compatibility. For new firmware, use the [assembler](tools/protocol_program.py) on `main` with the `flex-quad-wide-v1` profile and [instruction reference](docs/isa.md).

The [test workflow](.github/workflows/test.yaml) runs the pin tests on the selected revision. For the registered experiments it checks out the [original assembler](docs/current-release.md#check-the-tagged-checkout) at `buscraft-review-50mhz-r2`. That tag predates the `evidence/` directory.

| How I checked it | What the check covers |
|---|---|
| [Python model against RTL](test/build7_reference/) | The model and RTL agreed on 66,408 states across 256 generated programs. |
| [Engine and loader proof](test/build7_isa_proof/) | I checked one clock edge for all 65,536 instruction words and four loader reset routes. Simulation caught 224 of 298 planted edits, then 56 more in follow-up tests. |
| [Whole-chip proof](test/build7_whole/) | I checked the wiring and all 3,044 register bits outside SRAM for one clock edge, assuming matching memory responses. |
| [RTL-to-gate equivalence](results/build7/equivalence.json) | EQY and ABC matched the RTL to the routed logic with identical SRAM responses. Both caught a deliberate swap of two address bits. |
| [HX711 timing](experiments/build7/timing_audit/) | The 86.237 ns bound assumes capture on the expected cycle. One more clock puts the bound over 100 ns. With [identical reader clocks](experiments/matched-reader/), every data edge arrived at the same time with one engine running or four. |
| [GDS and prechecks](docs/current-release.md#physical-implementation) | All ten official prechecks passed in [Tiny Tapeout run 49094746040](https://github.com/stephenebert/buscraft-jane-street-asic/actions/runs/49094746040). The GDS matched the [archived layout](docs/submission-provenance.md#verify-the-hosted-layout) apart from timestamps. |

I used AI for design, programming, testing, analysis, editing and review. Three fresh AI coding sessions wrote firmware for [30 transmit roles](experiments/build7/census/TASKS.md), including FlexRay, DMX512 and USB Power Delivery. Three new sessions extended the prepared-message tests to [one live byte per role](experiments/build7/live_data/). Ten roles used scaled time.

- [Reviewer guide](docs/reviewer-start.md)
- [Results and limits](docs/results.md#what-i-tried-next), including [CAN retries after a stuffing error](experiments/can-drift/)
- [Build and test](docs/build-and-bringup.md)
- [Tagged review package and checksums](docs/current-release.md#get-the-review-package)
- [All documentation](docs/README.md)
- [License](LICENSE)
- [Third-party material](docs/third-party-materials.md)
