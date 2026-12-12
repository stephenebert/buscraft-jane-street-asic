# Buscraft in one page

**Two Linux drivers reported 0 °C when the sensor sent no temperature bytes.** One engine emulated the sensor and withheld its acknowledgement. A second watched the same pins and flagged the missing reply. In Linux 7.3.8 the [immediate retry](receive-retry.md#retrying-a-temperature-read) repeated the false reading without any bus activity. With [two local patches](../experiments/build7/driver_matrix/patches/), Linux reported the error and fetched a fresh temperature on retry.

## Judging criteria

Each row connects [Jane Street’s judging criteria](https://blog.janestreet.com/protocol-emulator-asic-competition/#submission-and-judging) to a test or design check on the [four-engine 50 MHz chip](current-hardware.md).

| Question | Evidence and limits |
|---|---|
| **Flexibility**<br>What changed after the layout froze? | The [eight-role draw](https://github.com/stephenebert/buscraft-asic/blob/0bb9f210380c25227e7efaac57ef1e2ea5d638b9/experiments/build7/receive_eight/README.md) scored 7 of 8. Four programs replied on the bus and three decoded accelerated inputs. DALI reached the registered cutoff and passed the longer run that started alongside it. [Replay the trial](receive-eight-replay.md). Three fresh AI sessions wrote [I²C, SD and MDIO responders](../experiments/build7/reactive/) before their test data was drawn. All three passed on RTL and routed gates. Compare [30 prepared roles](../experiments/build7/census/) with [one live byte per role](../experiments/build7/live_data/). Each 30-role trial used three fresh AI sessions. Ten roles needed scaled time. |
| **Protocols**<br>Which roles worked? | [All four SPI modes, 400 kHz I²C and full-duplex UART](controllers.md). Linux [enumerated a low-speed USB device](../experiments/build7/usb_device/) in simulation. The [Ethernet receiver](../experiments/build7/ethernet_rx/) checked spaced 64-byte frames at 10 Mbit/s. Its CRC took about 671 µs after capture. |
| **Architecture**<br>What can the engines do together? | [Watch the HX711 replay](reviewer-start.md#one-minute-hx711-replay). In [six separate timed comparisons](../experiments/build7/under_load/), two engines emulated and checked the sensor while two relayed SPI to UART. A stale reading raised an alarm without shifting any serial edge. |
| **Verification**<br>What could still go wrong? | Compare the [independent interpreter](../test/build7_reference/) with the [engine and loader proof](../test/build7_isa_proof/) and [whole-chip proof](../test/build7_whole/). Both proofs cover one clock edge and assume matching SRAM responses. The [HX711 bound of 86.237 ns](../experiments/build7/timing_audit/) assumes capture on the expected cycle. One extra cycle exceeds 100 ns. |
| **Write-up**<br>How do I check a claim? | Follow the [release guide](current-release.md) to replay the recordings offline. The [source map](repository-guide.md) leads to the assembler, firmware, testbenches and layout inputs. |

## Why fabricate it?

I could reproduce the driver errors in QEMU alone. On a chip I could measure the delay from a real reader’s clock edge to the sensor’s reply. Buscraft can generate the fault and check the same pins on one clock while two more engines relay traffic. I would sweep the reader’s clock phase under load and check whether every HX711 bit arrives within 100 ns. The simulator could pause Linux. The timing model cannot measure metastability. I have no board or silicon measurements. The Linux patches have no upstream confirmation.

The [results by origin](results.md) trace the 6×4 workloads through the move to 8×4. The [migration records](../results/build7/README.md#migration-records) show which earlier outcomes the 50 MHz design reproduced and where the timing changed.
