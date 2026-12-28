# Buscraft in one page

**Did the sensor actually send zero?** [The DS1621 sent two zero bytes on read 6 and none on read 8](reviewer-start.md#two-drivers-reported-a-temperature-the-sensor-never-sent). One engine played the sensor and a second flagged the missing acknowledgment. I also [disconnected both simulated I²C wires](../evidence/README.md#reconnecting-the-sensor). The Linux DS1621 and LM77 drivers each reported zero twice, once with the wires open and again after reconnection. The second time Linux didn't even clock the bus.

With a simulated DHT11, I sent 64% humidity. [Linux reported 160%.](../experiments/dht11-alignment/)

## Judging criteria

Each row connects [Jane Street’s judging criteria](https://blog.janestreet.com/protocol-emulator-asic-competition/#submission-and-judging) to a test or design check on the [four-engine 50 MHz chip](current-hardware.md).

| Question | Evidence and limits |
|---|---|
| **Flexibility**<br>What changed after the layout froze? | The [eight-role draw](https://github.com/stephenebert/buscraft-jane-street-asic/blob/0bb9f210380c25227e7efaac57ef1e2ea5d638b9/experiments/build7/receive_eight/README.md) scored 7 of 8. Four programs replied on the bus and three decoded accelerated inputs. DALI reached the registered cutoff and passed the longer run that started alongside it. [Replay the trial](receive-eight-replay.md). In a separate test I chose [12 programs that keep state](../evidence/README.md#twelve-programs). Each passed two sets of inputs drawn after hand-in. Compare [30 prepared roles](../experiments/build7/census/) with [one live byte per role](../experiments/build7/live_data/). In both trials I assigned ten roles to each of three [coding sessions](../README.md#firmware-authors). Ten roles needed scaled time. |
| **Protocols**<br>Which roles worked? | [All four SPI modes, 400 kHz I²C and full-duplex UART](controllers.md). Linux [enumerated a low-speed USB device](../experiments/build7/usb_device/) in simulation. My [Ethernet receiver](../experiments/ethernet-burst/) mixed bytes from two good frames. I stopped saving the payload and [checked the CRC as the bits came in](../experiments/ethernet-stream/). At 10 Mbit/s I sent 256 consecutive 64-byte frames at the minimum gap. Even at the [slow corner](../experiments/ethernet-stream/#when-do-i-read-the-answer), Buscraft accepted all 135 good frames and rejected all 121 damaged ones. |
| **Architecture**<br>What can the engines do together? | Two engines answered Linux as [two thermometers on one simulated wire](../experiments/shared-wire/). I disconnected the first and Linux found only the second. [Four devices drove their pins together for 4.38 µs](../evidence/README.md#four-replies) on functional gates. [Watch the HX711 replay](reviewer-start.md#one-minute-hx711-replay). In [six separate timed comparisons](../experiments/build7/under_load/), two engines emulated and checked the sensor while two relayed SPI to UART. A stale reading raised an alarm without shifting any serial edge. |
| **Verification**<br>What could still go wrong? | Compare the [independent interpreter](../test/build7_reference/) with the [engine and loader proof](../test/build7_isa_proof/) and [whole-chip proof](../test/build7_whole/). Both proofs cover one clock edge and assume matching SRAM responses. The [HX711 bound of 86.237 ns](../experiments/build7/timing_audit/) assumes capture on the expected cycle. One extra cycle exceeds 100 ns. |
| **Write-up**<br>How do I check a claim? | Run `python3 -B evidence/verify.py` for the [three follow-ups](../evidence/README.md). Follow the [release guide](current-release.md) to replay the recordings offline. The [source map](repository-guide.md) leads to the assembler, firmware, testbenches and layout inputs. |

## Why fabricate it?

I could reproduce the driver errors in QEMU alone. On a chip I could measure the delay from a real reader’s clock edge to the sensor’s reply. Buscraft can generate the fault and check the same pins on one clock while two more engines relay traffic. I would sweep the reader’s clock phase under load and check whether every HX711 bit arrives within 100 ns. The simulator could pause Linux. The timing model cannot measure metastability. I have no board or silicon measurements. The Linux patches have no upstream confirmation.

The [results by origin](results.md) trace the 6×4 workloads through the move to 8×4. The [migration records](../results/build7/README.md#migration-records) show which earlier outcomes the 50 MHz design reproduced and where the timing changed.
