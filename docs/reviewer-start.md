# Review Buscraft

I’d start with the recordings. From the repository root on `main`, run this with Python 3.11 or later.

~~~sh
python3 -B evidence/verify.py
~~~

If you see this line, you can stop here. The [checker](../evidence/README.md#check-the-recordings) uses the saved pins and logs. It doesn’t boot Linux or run a new simulation.

~~~text
PASS  Linux, four concurrent replies and twelve single-engine programs.
~~~

## One-minute HX711 replay

![Correct and stale HX711 runs aligned by conversion number. Only the stale run raises alarms on frames 4, 5 and 6.](figures/hx711-review-replay.gif)

**Watch frame 4.** The Linux driver selected B at the end of frame 3. Frame 4 is the first B reading. The left panel returns **6,407,047**. The right returns A’s **9,581,654**. Both calls succeed. The wrong value has the right length and the HX711 sends no channel label.

A second program knows the expected A and B values. It counts clock pulses to track the channel and compares each reply with the expected value. It flags frames 4, 5 and 6. Linux returns the first two and discards the third while switching back to A. In a separate one-shot test, only frame 4 was wrong. The alarm lasted 4.86 µs and the next B reading was correct.

The replay aligns [two Linux boots by conversion](../results/build7/replay.json). QEMU ran the unmodified driver against a functional simulation of the final gates. The harness could pause Linux and stretch time between transfers.

<details>
<summary>How the four-engine test and 100 ns timing study differ from this replay</summary>

In a separate four-engine test, I compared [six pairs of runs with cell delays](../experiments/build7/under_load/#can-a-sensor-fault-interrupt-the-other-engines). I replaced one HX711 reading in each faulty run while the other two engines relayed SPI data to UART. Only the faulty runs raised an alarm. Frame 5 recovered every time. The SPI and UART waveforms matched within each pair, even when [both runs skipped eight requests](../experiments/build7/under_load/) at the shortest gap. The latest changed HX711 bit took 59.710 ns **at the chip pins**.

In the [single-engine timing tests](../experiments/build7/under_load/#where-does-the-clock-start), I included the trip to the chip and back. The fixed-clock run peaked at 84.944 ns. I hadn’t yet checked the delays on wires inside the chip. In the jitter test I count only cell delays inside it. All 2,100 replies within the external delay budget arrived within 100 ns, the last at 84.962 ns.

I [repeated the same reads with one and four engines](../experiments/matched-reader/) in a separate test with internal wire delays. At the slow corner the latest change took 84.412 ns either way with 6–10 ns in and 10 ns back. Adding 25 ns on the way in made two bits late in each run.

The fixed-clock bound is 86.237 ns if the synchronizer captures the edge on the expected cycle. One extra cycle would put it at 106.237 ns. These are digital simulations and calculations.

</details>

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

**What if the application retries immediately?** On [Linux 7.3.8](receive-retry.md#retrying-a-temperature-read), all eight retries against simulated pins repeated the false reading from cache. The watcher saw no second I²C transfer. With the same local patches, both drivers reported the error and fetched fresh data on retry. I checked all four cases on both chip models.

What if Linux drives the pins itself? I first tried an [unused address](linux-pin-evidence.md). Then I [disconnected the simulated DS1621](../evidence/README.md#reconnecting-the-sensor) for one refresh. Linux's `i2c-gpio` driver made 16 unanswered attempts. After I reconnected the wires, the very next temperature read made no GPIO calls. The sensor and checker were on the isolated side of the break.

In a [separate test with 27 selected drivers](../evidence/README.md#one-missing-ack), the virtual adapter reported `EREMOTEIO` for a single missing ACK. Six drivers returned numbers. Extract the [offline replay](../demo/linux-evidence.zip?raw=true), open `linux-evidence/demo/drivers.html`, and switch the LM63 error from 121 to 6. The reading goes from −121 °C to −6 °C.

## Can I reload one engine while the others run?

While one engine was answering SPI, I started replacing another engine’s I²C program with a Modbus responder. Would the next SPI bit be late? I [tried 64 start times](../experiments/live-reload/#check-the-recordings). At every clock the other six pins and their output enables matched the run without a reload.

The [proof](../experiments/live-reload/formal/) assumes fixed routes. The other three engines have to see the same pin inputs and read the same data from memory. I changed the UART program to read a word that Modbus wrote. On transfer 90 UART sent `BA` instead of `52`. The frame started right on time.

## How did I check the hardware?

The [source map](repository-guide.md) identifies the four active modules. All ten [Tiny Tapeout prechecks](current-release.md#physical-implementation) passed. The [layout comparison](submission-provenance.md#verify-the-hosted-layout) traces the GDS back to the circuit I simulated. I have no board or silicon measurements.

With matching SRAM responses, [EQY and ABC](../results/build7/equivalence.json) agreed that the routed logic matched the RTL. I swapped two address bits in a copy. Both checks caught it.

The [independent model](../test/build7_reference/README.md) matched 66,408 engine states across 256 programs. Two [formal checks](../test/build7_properties/README.md) cover pad ownership and memory grants. The [routed timing audit](../experiments/build7/timing_audit/README.md) checks the HX711 registers used in the 86.237 ns calculation.

The [engine and loader proof](../test/build7_isa_proof/) covers one clock edge for all 65,536 instruction words and four loader reset routes with symbolic memory responses. Simulation caught 224 of 298 planted edits. Tests written after I examined the misses caught 56 more. The proof guide explains the 18 misses.

The [whole-chip proof](../test/build7_whole/) checks how the four engines, loaders, shared memory controller and pin routes work together for **one clock edge**. All 22 checks agreed with the reference equations across 3,044 register bits. The solver caught 32 planted errors in separate copies. The proof assumes matching SRAM responses. It covers digital state and outputs, leaving timing and protocol behavior to separate tests.

<details>
<summary>Power estimates and the SPI handoff failure</summary>

The [power study](../experiments/build7/power/) estimates 11.80–12.65 mW at typical conditions across four 12.8 µs windows. It does not establish peak power.

The [original SPI bridge](../examples/build7/mailbox/README.md) computed a valid CRC for **the wrong byte** when the next request arrived after 5 µs. The [revised firmware](../examples/build7/bridge/README.md#when-the-next-request-starts-early) passed 28/28 cases on both RTL and functional gates without an extra pin. It skips whole frames when full, so sustained traffic still needs pacing. At a 2.86 µs gap all 256 requests passed. In a [1,024-request RTL run](../experiments/build7/under_load/README.md), the first refusal came at request 302. The simulator sees the MISO output enable. A host cannot rely on seeing a refusal on the wire.

</details>

## Try a fault yourself

In your checkout, open `demo/playground/index.html` in a browser and click **Flip bit 7**. Engine 0 raises an alarm and engine 1 saves `E2` instead of `62`. The [offline lab](../demo/playground/) lets you edit five examples and step through a software model one clock at a time. If you have the [quick review ZIP](current-release.md#get-the-review-package), extract it and open `Buscraft-playground.html` for the same lab.

I also changed one bit in a copy of my [SD checksum program](../experiments/sd-block/). I wanted to know where I’d see the first difference on the wire. Run `python3 -B experiments/sd-block/challenge.py`. The interpreter makes its prediction before the checker opens the recordings. All 512 data bytes agree. The second CRC bit is wrong.

## How to check the protocol draws

**7 of 8 roles passed the preregistered receive-and-respond trial.** A beacon picked eight roles from 38 candidates. I started a fresh [coding session](../README.md#firmware-authors) for each role. I saved all eight programs before a second draw supplied the test inputs. All eight programs passed on RTL. Within the 30-minute wall-time limit on the routed-gate simulator, four programs replied on the protocol bus and three decoded accelerated inputs and reported a value on a separate UART pin. DALI timed out. A longer run started alongside the registered attempt and passed in 54 minutes on the same netlist, with all 270 pin records matching RTL. [Scorecard](https://github.com/stephenebert/buscraft-jane-street-asic/blob/0bb9f210380c25227e7efaac57ef1e2ea5d638b9/experiments/build7/receive_eight/README.md) and [replay commands and dependencies](receive-eight-replay.md).

**How long did the reader wait?** I ran the same eight programs on new inputs with cell and wire delays. DALI started its reply after 4.162 ms at each corner. The [predictions and recordings](../experiments/eight-timing/observations/) include the interrupted attempts and an offline check.

<details>
<summary>How I registered the other draws and checked the programs</summary>

The [three-role draw](../experiments/build7/blind/beacon.json) and [30-role draw](../experiments/build7/census/beacon.json) each include a private GitHub branch event and two copies of the public beacon response. The archived event gives the registration time. The signed public rounds supply the random values needed to reproduce both selections offline. Checking that the bundled plans match the files in those two registered commits requires access to the earlier private repository.

For the transmitter draw, 49 catalogue entries passed the initial screen and 35 met the [registered selection rules](../experiments/build7/census/PLAN.md#eligible-roles-and-selection). The beacon selected 30, and all 30 sent the assigned messages. A [later check on the same recordings](../experiments/build7/census/README.md#check-the-payload-fields) verifies which byte carries the humidity value and which audio slot carries the sample.

For the [live-request trial](../experiments/build7/reactive/README.md#what-was-fixed-when), a second draw supplied the inputs after firmware hand-in. From the root of the [tagged checkout](current-release.md#check-the-tagged-checkout), run `python3 -B -m experiments.build7.reactive.commits` to verify the registered source files and confirm the firmware commit directly followed the plan.

</details>

## More results

<a id="usb-gamepad-replay"></a>
<a id="usb-retry-proof"></a>

My gamepad [sent the pressed report twice](usb-gamepad.md). Linux saw one press. The button and the USB data toggle selected one of four prepared packets. [What if I release the button before the retry?](usb-gamepad.md#usb-retry-proof)

<a id="ways-to-test-the-same-chip"></a>
<a id="what-did-the-engine-compute"></a>

The [USB transmitter](../experiments/build7/packets/usb/) took a byte after startup and computed the checksum. The [device Linux enumerated](../experiments/build7/usb_device/) selected prepared replies. The [results table](results.md#ways-to-test-the-same-chip) separates the two tests.

<a id="what-could-i-add-after-the-layout-was-fixed"></a>

I also tried [three roles drawn after I fixed the layout](results.md#what-could-i-add-after-the-layout-was-fixed). My MDIO program read back all four words and still missed the timing requirement.

<a id="what-the-software-saw"></a>

The [host results](results.md#what-the-software-saw) include Linux drivers, a libmodbus client and MicroPython on an emulated Pico. For a fresh simulation, [run the Modbus counter](../README.md#run-the-modbus-example) with Icarus Verilog.

[Judging criteria](judges-brief.md#judging-criteria) | [Chip layout](current-hardware.md) | [Instructions](isa.md#instruction-words) | [Build and test](build-and-bringup.md) | [Protocol tests](build7-experiments.md)
