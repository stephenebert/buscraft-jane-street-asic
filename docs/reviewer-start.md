# Review Buscraft

[Judging criteria](judges-brief.md#judging-criteria) | [Source map](repository-guide.md)

On `main`, [one command](../README.md#check-the-recordings) checks the [disconnected sensor and 27 drivers](../evidence/README.md), [four simultaneous replies](../evidence/README.md#four-replies) and [twelve programs for one engine](../evidence/README.md#twelve-programs). The recordings come with the checkout.

- [Predict the first wrong bit in an SD read](../experiments/sd-block/) with `python3 -B experiments/sd-block/challenge.py`. The interpreter runs before the checker opens the pin recordings.
- [Try a fault yourself](#try-a-fault-yourself) or [run the 50 MHz Modbus simulation](../README.md#run-the-modbus-example).
- Watch the [HX711](#one-minute-hx711-replay) or [USB gamepad](#usb-gamepad-replay) replay, or compare [two Linux drivers](#two-drivers-reported-a-temperature-the-sensor-never-sent).
- Check the [hardware](#how-did-i-check-the-hardware), [results by origin](results.md) and [6×4 to 8×4 reruns](historical-replays.md#check-the-recordings).

## One-minute HX711 replay

![Correct and stale HX711 runs aligned by conversion number. Only the stale run raises alarms on frames 4, 5 and 6.](figures/hx711-review-replay.gif)

**Watch frame 4** in the replay. The Linux driver selected B at the end of frame 3. Frame 4 is the first B reading. The left panel returns **6,407,047**. The right returns A’s **9,581,654**. Both calls succeed. The wrong value has the right length and the HX711 sends no channel label.

A second program knows the expected A and B values. It counts clock pulses to track the channel and compares each reply with the expected value. It flags frames 4, 5 and 6. Linux returns the first two and discards the third while switching back to A. In a separate one-shot test, only frame 4 was wrong. The alarm lasted 4.86 µs and the next B reading was correct.

The replay aligns [two Linux boots by conversion](../results/build7/replay.json). QEMU ran the unmodified driver against a functional simulation of the final gates. The harness could pause Linux and stretch time between transfers.

<details>
<summary>How the four-engine test and 100 ns timing study differ from this replay</summary>

In a separate four-engine test, I compared [six pairs of runs with cell delays](../experiments/build7/under_load/#can-a-sensor-fault-interrupt-the-other-engines). I replaced one HX711 reading in each faulty run while the other two engines relayed SPI data to UART. Only the faulty runs raised an alarm. Frame 5 recovered every time. The SPI and UART waveforms matched within each pair, even when [both runs skipped eight requests](../experiments/build7/under_load/) at the shortest gap. The latest changed HX711 bit took 59.710 ns **at the chip pins**.

The [older single-engine tests](../experiments/build7/under_load/#where-does-the-clock-start) included the trip to the chip and back. The fixed-clock run peaked at 84.944 ns. I hadn’t yet checked a wire inside the chip. In the jitter test I count only cell delays inside the chip. All 2,100 replies within the external delay budget arrived within 100 ns, the last at 84.962 ns.

I [repeated the same reads with one and four engines](../experiments/matched-reader/) in a separate test with internal wire delays. At the slow corner the latest change took 84.412 ns either way with 6–10 ns in and 10 ns back. Adding 25 ns on the way in made two bits late in each run.

The fixed-clock bound is 86.237 ns if the synchronizer captures the edge on the expected cycle. One extra cycle would put it at 106.237 ns. These are digital simulations and calculations.

</details>

The [chip layout](current-hardware.md) shows all five memories. Follow the [instruction reference](isa.md#instruction-words) to see how an engine shifts a bit, or compare the [protocol tests and their limits](build7-experiments.md).

## Two drivers reported a temperature the sensor never sent

**Linux reported 0 °C.** In a simulation of Buscraft’s routed circuit, one engine played an I²C sensor and withheld its acknowledgement. Another flagged the missing reply. The DS1621 and LM77 drivers in Linux 6.12 both turned the adapter’s error into a temperature.

I tested [two local fixes](../experiments/build7/driver_matrix/#testing-the-two-fixes) on the same circuit. Then I bypassed the chip model and repeated the test [in QEMU alone](../experiments/build7/driver_matrix/#repeat-the-failure-without-a-chip-model). Here’s what the application saw in that second test.

| Driver | What the adapter returned | Stock Linux | Patched Linux |
|---|---|---|---|
| Both | `00 00` | 0 °C | 0 °C |
| Both | `ENXIO`, no data | 0 °C | `ENXIO` |
| LM77 | `FF 88` | −7.5 °C | −7.5 °C |
| LM77 | `EREMOTEIO`, no data | −7.5 °C | `EREMOTEIO` |

The [driver calculations](../experiments/build7/driver_matrix/#why-two-readings-are-especially-interesting) explain why each error produced a plausible temperature. The [eight boot logs](../results/build7/driver_matrix/standalone/captures.zip) include all 48 reads.

**What if the application retries immediately?** On [Linux 7.3.8](receive-retry.md#retrying-a-temperature-read), all eight retries against simulated pins repeated the false reading from cache. The watcher saw no second I²C transfer. With the same local patches, both drivers reported the error and fetched fresh data on retry. The [retry records](receive-retry.md#retrying-a-temperature-read) show all four cases on both chip models.

What if Linux drives the pins itself? I first tried an [unused address](linux-pin-evidence.md). Then I [disconnected the simulated DS1621](../evidence/README.md#reconnecting-the-sensor) for one refresh. Linux's `i2c-gpio` driver made 16 unanswered attempts. After I reconnected the wires, the very next temperature read made no GPIO calls. The sensor and checker were on the isolated side of the break.

In a [separate test with 27 selected drivers](../evidence/README.md#one-missing-ack), the virtual adapter reported `EREMOTEIO` for a single missing ACK. Six drivers returned numbers. Switch the error code in the offline replay and watch which temperatures change.

## Try a fault yourself

In your checkout, open `demo/playground/index.html` in a browser and click **Flip bit 7**. Engine 0 raises an alarm and engine 1 saves `E2` instead of `62`. The [offline lab](../demo/playground/) lets you edit five examples and step through a software model one clock at a time. If you have the [quick review ZIP](current-release.md#get-the-review-package), extract it and open `Buscraft-playground.html` for the same lab.

For a fault on the simulated chip, see [what reached Linux over SocketCAN](../experiments/build7/socketcan/). Linux sent 12 messages and got 11 replies. I damaged the second request on the wire. The next reply was `37` in hex, the result for the previous good byte. Accepting the damaged request would have produced `59`. When the adapter rejected the final reply, Buscraft sent it again and Linux saw it once. The [wire trace](../results/build7/socketcan/gates/events.csv) and [Linux console](../results/build7/socketcan/gates/guest/guest.txt) show both sides.

## USB gamepad replay

**The gamepad sent the pressed report twice. Linux saw one press.** The button pin and the USB data toggle selected one of four pre-encoded packets. On poll 4 the simulated host accepted the pressed report and withheld its acknowledgement. On poll 5 the gamepad repeated the same packet. The host acknowledged the duplicate and discarded it. On poll 6 the release reached Linux. The polls were 10 ms apart in simulated time.

The first firmware kept sending unchanged reports after Linux asked for updates only on changes. I registered a separate trial for the fix. For each version I locked the firmware before a local random draw picked the press and release polls. I ran each version with and without the dropped acknowledgement on RTL and functional routed gates. In all four corrected runs, the Linux 5.13-rc1 USB monitor recorded three completed reports, `00 01 00` (released, pressed, released). The input driver delivered one press and one release.

In an earlier wire-only pilot, I released the button before the retry. The first firmware still repeated the pressed report. That pilot used RTL and routed gates before the first draw. All gamepad gate runs used the submitted netlist without propagation delays.

Download `Buscraft-usb-gamepad.zip` from [the release assets](https://github.com/stephenebert/buscraft-jane-street-asic/releases). These commands use Python 3.11 or newer to decode saved pins and check them against the saved Linux logs. The ZIP’s README gives separate instructions for running new simulations. Start in your download directory and extract into a fresh folder.

~~~sh
echo '0fa938226a62b0a6259e68d43a86e780006b2b7de5f1e40d4c76aa87ba3d7608  Buscraft-usb-gamepad.zip' | shasum -a 256 -c -
unzip -q Buscraft-usb-gamepad.zip -d buscraft-gamepad
cd buscraft-gamepad
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
~~~

Look for `Corrected gates-drop: 3 idle NAKs, 3 completed Linux reports, BTN_GAMEPAD [1, 0]`. A NAK here means the device had no changed state to send.

### USB retry proof

What if you release the button *before* the host retries? The corrected firmware keeps the outstanding report and its DATA0 or DATA1 toggle until it receives an ACK. Once the host acknowledges the retry, the next poll can report the release. The proof covers a configured endpoint receiving valid, consecutive polls. It assumes the receiver delivers each packet event and the device stays configured.

I also checked the wires for both button states and both toggles. All four cases passed on RTL and again on functional routed gates. The original poll and its retry began 10 ms apart. The other polls were 200 µs apart. For those four host schedules, the RTL proof covers any digital button changes during the retry interval. The USB data edges matched on gates. Two auxiliary receiver signals sometimes changed one 20 ns clock earlier on gates. These tests exercise the device with a simulated host. The Linux result is in the replay above.

Download `Buscraft-USB-retry-proof.zip` from [the release assets](https://github.com/stephenebert/buscraft-jane-street-asic/releases). In your download directory, use Python 3.11 or newer to replay the saved pins and check the report selected by the firmware.

~~~sh
echo '585b61f821b165bd90cdc214fb64f925b01e323374628e9ed4ba48aea8e309cc  Buscraft-USB-retry-proof.zip' | shasum -a 256 -c -
unzip -q Buscraft-USB-retry-proof.zip -d buscraft-usb-retry-proof
cd buscraft-usb-retry-proof
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
~~~

To run the proofs again, use `python3 -B verify.py --prove` in the extracted directory with the Python package `z3-solver` installed and `yosys` on your PATH. I used Z3 4.15.3 and Yosys 0.69+75.

## Ways to test the same chip

For a timing example, [read the first word on B](../experiments/reader-assignment/). Swapping two engines changes which clock captures the input in simulation. The [timing record](../experiments/timing-runs/) lists the tests I repeated after finding a simulator error in the wire delays.

| Try | What to look for |
|---|---|
| [Change only the adapter error](../experiments/build7/driver_matrix/#why-two-readings-are-especially-interesting) | The pin traces stayed the same. With `EREMOTEIO`, the original DS1621 and LM77 drivers returned −0.438 °C and −7.500 °C. With `ENXIO`, both returned 0 °C. The local patches passed each error back to the caller. |
| [Send live data in 30 roles](../experiments/build7/live_data/) | Three fresh AI sessions wrote the programs. All 30 first submissions passed with two hidden bytes per role, one per boot. In the [earlier draw](../experiments/build7/census/), the same roles used a pin to select a prepared message. Here each program read the byte after startup. Ten roles used scaled time. |
| [Check a timing guarantee](../experiments/build7/certificates/) | The [CRC-8 bound](serial-timing.md#spi) supports about 2.39 MHz. At 2.632 MHz the [repeat with wire delays](../experiments/pin-deadlines/) caught two late replies out of 48. Nine extra instructions got all 48 through. |
| [Enumerate a USB device from Linux](../experiments/build7/usb_device/) | Linux read both descriptors and selected configuration 1. Four engines handled the packets on the simulated pins. The adapter mirrored the address change. |
| [Drive SPI and I²C, send and receive UART](controllers.md) | Four bytes under one select in all four SPI modes, a 400 kHz I²C read with clock stretching and four simultaneous UART frames. Late SPI data silently shifted the reply by one bit. |
| [Change the data after assembly](../experiments/build7/reactive/#what-was-fixed-when) | I prepared four tasks, examples and a grader in advance. After the draw, three fresh AI sessions each wrote one responder. I registered all three programs privately 123 seconds after the draw. A second public draw supplied the test data 60 seconds later. All three passed on RTL and functional gates. |
| [Lose CAN arbitration](../experiments/build7/can_arbitration/) | Buscraft lost, received the winning frame and retried. [Separate transmit and receive pins](../experiments/build7/can_transceiver/) exposed 8 µs of erroneous drive when I deliberately changed the read route. |
| [Write on one bus and read on another](../experiments/build7/under_load/README.md) | SMBus and a custom SPI format shared one block of up to six bytes. The hosts took turns. All 40 reads returned the last valid block, including after 16 rejected writes. RTL and functional gates matched. |
| [Run three buses together](three-buses.md) | Nine single-bus faults, nine recoveries. All 18 unaffected peer waveforms matched clean controls. |
| [Read a live Modbus register](../examples/build7/README.md) | A single engine checks a request, increments a 16-bit value across a byte boundary and generates a fresh reply CRC. |
| [Check the MDIO, TM1637 and SENT draw](#what-could-i-add-after-the-layout-was-fixed) | One engine ran MDIO, TM1637 and SENT in separate tests. Each program produced different outputs when its inputs changed. |
| [Trace the 6×4 workloads](../results/build7/README.md#migration-records) | Earlier SPI, JTAG, Linux and interrupt experiments replayed at 50 MHz, including the known misses. |

## How to check the protocol draws

**7 of 8 roles passed the preregistered receive-and-respond trial.** A beacon picked eight roles from 38 candidates. Eight fresh AI coding sessions wrote one program each before a second draw supplied the test inputs. All eight programs passed on RTL. Within the 30-minute wall-time limit on the routed-gate simulator, four programs replied on the protocol bus and three decoded accelerated inputs and reported a value on a separate UART pin. DALI timed out. A longer run started alongside the registered attempt and passed in 54 minutes on the same netlist, with all 270 pin records matching RTL. [Scorecard](https://github.com/stephenebert/buscraft-jane-street-asic/blob/0bb9f210380c25227e7efaac57ef1e2ea5d638b9/experiments/build7/receive_eight/README.md) and [replay commands and dependencies](receive-eight-replay.md).

**How long did the reader wait?** I ran the same eight programs on new inputs with cell and wire delays. DALI started its reply after 4.162 ms at each corner. The [predictions and recordings](../experiments/eight-timing/observations/) include the interrupted attempts and an offline check.

The [three-role draw](../experiments/build7/blind/beacon.json) and [30-role draw](../experiments/build7/census/beacon.json) each include a private GitHub branch event and two copies of the public beacon response. The archived event gives the registration time. The signed public rounds supply the random values needed to reproduce both selections offline. Checking that the bundled plans match the files in those two registered commits requires access to the earlier private repository.

For the transmitter draw, 49 catalogue entries passed the initial screen and 35 met the [registered selection rules](../experiments/build7/census/PLAN.md#eligible-roles-and-selection). The beacon selected 30, and all 30 sent the assigned messages. A [later check on the same recordings](../experiments/build7/census/README.md#check-the-payload-fields) verifies which byte carries the humidity value and which audio slot carries the sample.

For the [live-request trial](../experiments/build7/reactive/README.md#what-was-fixed-when), a second draw supplied the inputs after firmware hand-in. From the root of the [tagged checkout](current-release.md#check-the-tagged-checkout), run `python3 -B -m experiments.build7.reactive.commits` to verify the registered source files and confirm the firmware commit directly followed the plan.

## How did I check the hardware?

The [source map](repository-guide.md) identifies the four active modules. The [hosted layout comparison](submission-provenance.md#verify-the-hosted-layout) shows how to check the ten Tiny Tapeout prechecks from run `48229653967` and compare its GDS with the engineering layout. I have no board or silicon measurements.

The [independent model](../test/build7_reference/README.md) matched 66,408 engine states across 256 programs. Two [formal checks](../test/build7_properties/README.md) cover pad ownership and memory grants. The [routed timing audit](../experiments/build7/timing_audit/README.md) checks the HX711 registers used in the 86.237 ns calculation.

The [engine and loader proof](../test/build7_isa_proof/) covers one clock edge for all 65,536 instruction words and four loader reset routes with symbolic memory responses. Simulation caught 224 of 298 planted edits. Tests written after I examined the misses caught 56 more. The proof guide explains the 18 misses.

The [whole-chip proof](../test/build7_whole/) checks how the four engines, loaders, shared memory controller and pin routes work together for **one clock edge**. All 22 checks agreed with the reference equations across 3,044 register bits. The solver caught 32 planted errors in separate copies. The proof assumes matching SRAM responses. It covers digital state and outputs, leaving timing and protocol behavior to separate tests.

<details>
<summary>Power estimates and the SPI handoff failure</summary>

The [power study](../experiments/build7/power/) estimates 11.80–12.65 mW at typical conditions across four 12.8 µs windows. It does not establish peak power.

The [original SPI bridge](../examples/build7/mailbox/README.md) computed a valid CRC for **the wrong byte** when the next request arrived after 5 µs. The [revised firmware](../examples/build7/bridge/README.md#when-the-next-request-starts-early) passed 28/28 cases on both RTL and functional gates without an extra pin. It skips whole frames when full, so sustained traffic still needs pacing. At a 2.86 µs gap all 256 requests passed. In a [1,024-request RTL run](../experiments/build7/under_load/README.md), the first refusal came at request 302. The simulator sees the MISO output enable. A host cannot rely on seeing a refusal on the wire.

To write a program, start with the [architecture and instruction set](isa.md).

</details>

## What did the engine compute?

<details>
<summary>Computed packets, prepared USB replies and the two 30-role trials</summary>

In the [one-engine USB transmitter](../experiments/build7/packets/usb/), the fixture supplied all 256 byte values and one repeat after startup. The program computed the checksum and inserted stuffed bits. All 257 DATA0 packets decoded correctly.

In the [four-engine USB device](../experiments/build7/usb_device/), the firmware checked incoming addresses and checksums, selected precomputed replies and waited for acknowledgments. In each of the three main runs (RTL, functional gates and slow-corner gates), six control transfers used 69 packets. The 23 replies began 1.887–2.633 µs after the host released SE0. The [virtual host controller](../experiments/build7/usb_device/linux/) handled `SET_ADDRESS` locally. The adapter replayed it on the pins before using address 2. QEMU could pause. The test covers control endpoint zero and omits physical attachment and reset.

For [10 Mbit/s Ethernet reception](receive-retry.md#receiving-ethernet), the four engines recovered bits from one digital input, stored 64 bytes and checked CRC-32. [All 18 outcomes](../experiments/build7/ethernet_rx/) matched across three delay corners, including rejection and recovery. The sampler alone passed **180/180** trials at 5 ns bounded jitter and **56/60** at 6 ns. The CRC took about 671 µs after capture. I tested spaced frames without a physical link. The [Ethernet transmitter](../experiments/build7/packets/ethernet/) used a prepared frame.

- [Ethernet firmware and testbench](../experiments/build7/ethernet_rx/)
- [Linux retry harness](../experiments/build7/linux_retry/)
- [Check both recordings offline](receive-retry.md#check-the-recordings)

In the [original draw](../experiments/build7/census/TASKS.md), three fresh AI sessions wrote ten prepared-message programs each. All 30 passed. I wrote some field checks after seeing the decoder output. The [trial timeline](../experiments/build7/census/README.md#how-blind-was-the-trial) explains the grading. The roles include line codes and device commands.

Three new AI sessions wrote the [live trial](../experiments/build7/live_data/) programs. The 499-word USB Power Delivery program received `F1` in one boot and `18` in another. The same firmware computed each packet’s CRC and encoded the bits. Across the 30 roles, external decoders recovered [all 60 outputs](../results/build7/live_data/report.json). The grader rejected every swapped expectation. Each task varied one input byte.

For [PXX1](../experiments/build7/census/pxx1/CASES.md), the next 16 bytes arrived **after** the program started. The chip computed the checksum and inserted up to 26 zeros. In the [I²S fault test](../experiments/build7/census/isolation/README.md), an early boundary and a late one each raised an error. The receiver returned the next sample correctly both times. A second engine made nine DAC writes without moving a single edge.

</details>

## What could I add after the layout was fixed?

I recorded six candidate tasks and their pass conditions before a public randomness beacon picked one from each pair. Each program ran separately on the same 50 MHz layout. RTL and the final gates agreed on **1,535 pin records**. I changed the inputs and kept each program unchanged. All **1,538 additional records** matched too.

| Task | Words out of 512 | What to check |
|---|---:|---|
| [MDIO at 1 MHz](../experiments/build7/blind/mdio/REPORT.md) | 75 | All four words read back correctly. The target ignored a read to another device and answered the next one. Its 70 ns output delay exceeded TI’s 30 ns maximum for the DP83848x. |
| [TM1637 at 100 kHz](../experiments/build7/blind/tm1637/REPORT.md) | 52 | The display fixture acknowledged seven bytes, ignored a key read by design and accepted the next write. A diagnostic reproduced all three segment bytes. |
| [SENT with 3 µs ticks](../experiments/build7/blind/sent/REPORT.md) | 155 | Live inputs selected stored messages and checksums. The decoder rejected a damaged frame and accepted its corrected repeat. |

These are functional simulations without propagation delays. The [quick kit](current-release.md) checks the recordings and rejects an altered copy for each role. To reassemble the programs and check the captures, run `python3 -B -m experiments.build7.blind.verify` from the root of the [tagged checkout](current-release.md#check-the-tagged-checkout). The [trial report](../experiments/build7/blind/README.md) includes the registration, draw and instructions for new simulations.

## What the software saw

| Host and fault | Observed outcome | Recovery or limitation |
|---|---|---|
| [MicroPython on an emulated Pico](../experiments/build7/rp_host/) | The host detected a conflicting pin assignment. It cleared the error, loaded four programs and checked all 2,048 instruction slots. | SPI and UART ran while the checker caught a stale HX711 reading. The next reading was correct. |
| Linux HX711, one stale conversion | A successful read contained the wrong sample. | One alarm, then a correct B read. |
| Linux SHT4x, wrong checksum or wrong value | A bad checksum produced `EIO`. A valid checksum on 21.992 °C passed. | The next value was 26.093 °C. |
| Linux I²C, withheld approval | The target released its clock after 16.00002 ms. UART sent 781 complete frames in each busy boot. | Retry delivered `01 A5`. The deliberately faulty version delivered `00 5A` with a successful ioctl. |
| Unchanged libmodbus client, damaged request CRC | Silence caused a 65-second simulator timeout. | The client read `A53C` on the same connection without restarting either engine. A separate late-reply case needed an explicit seven-byte flush. |

The libmodbus experiment uses the earlier **two-engine** firmware. The new **one-engine** test uses a pin-level requester. These experiments characterize the programs and host behavior. The two local Linux fixes have no upstream confirmation.

- [Check the experiments and proofs](build7-experiments.md)
- [Reproduce a run](build-and-bringup.md)
- [Source map](repository-guide.md)
- [Which files came from the hosted run?](submission-provenance.md)
