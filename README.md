# Buscraft

**A four-engine ASIC for emulating peripherals and testing device drivers**

Stephen Ebert, Jane Street Protocol Emulator ASIC Competition

[**Read the paper (PDF)**](docs/Buscraft.pdf) | [Judging criteria](docs/judges-brief.md) | [Source map](docs/repository-guide.md)

[![Build 7 tests and pin recordings](https://github.com/stephenebert/buscraft-jane-street-asic/actions/workflows/test.yaml/badge.svg?branch=main)](https://github.com/stephenebert/buscraft-jane-street-asic/actions/workflows/test.yaml) [![Tiny Tapeout GDS and precheck](https://github.com/stephenebert/buscraft-jane-street-asic/actions/workflows/gds.yaml/badge.svg?branch=main)](https://github.com/stephenebert/buscraft-jane-street-asic/actions/runs/49094746040)

I programmed one Buscraft engine to imitate a DS1621 temperature sensor. I set the temperature to 28 °C and disconnected both simulated I²C wires for one read. Linux reported 0 °C. **I reconnected the wires and got 0 °C again.**

Linux reported the second zero without making a single GPIO call. The driver had cached the error code and converted it to 0 °C again. I [changed the driver](evidence/README.md#reconnecting-the-sensor) to check for errors before updating the cache. The patched driver went back to the sensor and got 28 °C.

I also gave Buscraft a simulated SPI device without telling it how the bits were wired. I flipped one bit in one reply. Buscraft [chose which byte to send again](#can-it-work-out-what-to-emulate) and worked out the wiring.

In another test I started reloading one engine partway through another engine’s SPI reply. [Would the next bit still come out on time?](#one-layout-different-programs)

## Check the recordings

From the repository root, run the recording verifier with Python 3.11 or later. It uses only the standard library.

~~~sh
python3 -B evidence/verify.py
~~~

The [offline check](evidence/README.md#check-the-recordings) rejects deliberately altered recordings. A successful run ends with

~~~text
PASS  Linux, four concurrent replies and twelve single-engine programs.
~~~

If you only have time for one check, I’d run the verifier. Everything below is optional.

[Reconnect the thermometer](#try-it) | [Try the SPI puzzle](#can-it-work-out-what-to-emulate) | [Run a fresh RTL simulation](#run-the-modbus-example)

## One layout, different programs

I gave each [50 MHz engine](docs/current-hardware.md#follow-one-sensor-bit) 512 instruction words and a turn at the shared 1 KiB SRAM every fourth clock. The [four engines](src/README.md) share eight pins. The layout fits in 8 × 4 Tiny Tapeout tiles. I have no board or silicon measurements.

![Four engines take turns on shared SRAM. Below them the HX711 clock rises on UIO0 and engine 0 sends a bit on UIO1.](docs/figures/buscraft-engines.png)

*I made the HX711 scale converter on engine 0 repeat a reading. [Engine 1 caught it](experiments/build7/under_load/). On engines 2 and 3, every SPI and UART edge stayed put.*

For the reload test I wrote `52` and `D3` over I²C, then [switched engine 0 to Modbus](experiments/live-reload/). My first register read came back `52D3`. Both programs used the same two words in SRAM. The host never copied the bytes.

I tried 64 different start times for the reload. The next SPI bit never moved. All six pins on engines 1, 2 and 3 matched the run without a reload, clock for clock. [Check the recordings and the saved proof.](experiments/live-reload/#check-the-recordings)

## Try it

Extract [linux-evidence.zip](demo/linux-evidence.zip?raw=true) and open `linux-evidence/demo/index.html` locally. Select **Reconnect**, then **Local patch**. Try **Genuine 0 °C**. Watch the data wire. For a genuine zero, the sensor sends two zero bytes.

<a id="can-it-work-out-what-to-emulate"></a>

## Can Buscraft work out what to emulate?

My mystery SPI device shuffled the bits of a byte and inverted some of them. Buscraft asked four questions. I flipped one bit in one reply. **[Which byte would you send again?](experiments/four-questions/)** Open `experiments/four-questions/index.html` locally to try it.

I disconnected the device. In RTL, Buscraft answered all 256 inputs over SPI. I changed one program, sent the same 256 bytes in reverse order over I²C and got the same answers.

## What else did I try?

| Question | What I saw in simulation |
|---|---|
| What if I withhold one acknowledgment? | Of [27 Linux drivers](evidence/README.md#one-missing-ack), 21 returned the error. Six gave me numbers, including three readings of −121 °C. |
| How did Linux get [160% humidity](experiments/dht11-alignment/)? | I sent 24.1 °C and 64% humidity. The driver started decoding one bit early and read 12 °C and 160%. Both checksums passed. |
| How many answers can I get at −0.5 °C? | I set [four thermometers](experiments/four-thermometers/) to the same temperature and got three answers. I swapped the alarm limits. [The other two readings were wrong.](experiments/mainline-sensors/#which-two-were-wrong) |
| [Which thermometer did I unplug?](experiments/shared-wire/) | Engine 2 picked up two IDs from a recording. Engines 0 and 1 answered Linux on one simulated wire. I disconnected the first. Linux found only the second. [What if both answered a temperature request?](experiments/warm-pair/) |
| Can all four engines answer at once? | [Microwire, SWD, 1-Wire and DALI](evidence/README.md#four-replies) drove their pins together for 219 clocks. I changed one request at a time. The other three buses matched edge for edge. |
| Where would the first wrong bit appear? | I changed one instruction bit in an SD checksum program. [My interpreter predicted](experiments/sd-block/#reproduce) that all 512 data bytes would match and the first difference would be the second CRC bit. Both RTL and gates matched the prediction. |
| Could Buscraft handle inputs chosen after the programs were finished? | I [drew eight tasks](docs/receive-eight-replay.md), saved the programs, then drew the inputs. Only DALI hit my gate simulator’s 30-minute limit. In a [separate run with wire delays](experiments/eight-timing/observations/) all eight met their deadlines at three corners. |

Linux also [enumerated a USB device](experiments/build7/usb_device/) with prepared replies. My [Ethernet receiver](experiments/ethernet-burst/) mixed bytes from two frames. I [stopped saving the payload](experiments/ethernet-stream/) and checked 256 frames at the minimum gap. Slowing the sender by 100 ppm cost me a good frame.

### A bit arrived 412 ps late

My simulated HX711 reader got `42CFEE` instead of `C2CFEE`. The reader sampled at 100 ns. The first bit went high at 100.412 ns. I [swapped two engines](experiments/reader-assignment/), left the pins alone and saw the first bit go high at 80.298 ns. I allowed 22 ns for the return wire in that slow-corner simulation.

[Which engine would you pick for JTAG?](experiments/pin-deadlines/) Look for the falling edge.

~~~sh
python3 -B experiments/pin-deadlines/deadline.py jtag --corner slow --phase-ps 18500
~~~

## Run the Modbus example

Run the [199-word program](examples/build7/modbus.py) against its [testbench](examples/build7/modbus_tb.sv) with Python 3.11+ and Icarus Verilog. Use a new output directory each time.

~~~sh
python3 -B -m examples.build7.run --mhz 50 --counter-only --out build/short
python3 -B examples/build7/decode.py --counter-only build/short
~~~

In the three `tx` fields look for `00ff`, silence after the bad checksum, then `0100` on retry. The bad request didn’t advance the counter.

## Check the design

`build7` is the 50 MHz submission. The top module still ends in `flex6`. Use the [assembler](tools/protocol_program.py) on `main` with `flex-quad-wide-v1` and the [instruction timings](docs/isa.md#counting-clocks).

My Icarus build could [drop an internal wire delay](experiments/wire-delay/). The [timing record](experiments/timing-runs/) separates the reruns from the older tests. I count the older ones for cell delays only.

I run the [pin tests](.github/workflows/test.yaml) on `main`. The workflow replays the firmware trials with [the original assembler from the review tag](docs/current-release.md#check-the-tagged-checkout). All ten [Tiny Tapeout prechecks](docs/current-release.md#physical-implementation) passed. The [18 layout inputs](experiments/build7/qualification-inputs.sha256) are unchanged since [the source rebuild](https://github.com/stephenebert/buscraft-jane-street-asic/actions/runs/49094746040). See the [proofs and gate checks](docs/reviewer-start.md#how-did-i-check-the-hardware).

<a id="firmware-authors"></a>

I used AI for design, programming, testing, analysis, editing and review. The tools wrote the trial firmware and the twelve sensor profiles. Here’s [what the firmware authors knew](docs/reviewer-start.md#how-to-check-the-protocol-draws) before each draw.

- [Reviewer guide](docs/reviewer-start.md)
- [Results and limits](docs/results.md)
- [Build and test](docs/build-and-bringup.md)
- [Tagged review package and checksums](docs/current-release.md#get-the-review-package)
- [All documentation](docs/README.md)
- [License](LICENSE)
- [Third-party material](docs/third-party-materials.md)
