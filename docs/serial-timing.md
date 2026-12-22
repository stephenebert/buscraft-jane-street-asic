# Measured limits in simulation

**Correction for the CRC-8 reply at 2.632 MHz.** The [repeat with internal wire delays](../experiments/pin-deadlines/) passed **46 of 48** with the original 86 words and **48 of 48** with 95 words. Minimum setup was 45.056 and 51.306 ns respectively. I kept the earlier sweep below so you can see what changed.

I sampled the following rates on the final 50 MHz design. The fixture adds 10 ns in each direction. I count this earlier sweep as [cell delays only](../experiments/timing-runs/) because Icarus could drop the delays on internal wires.

## SPI

| Reply | Clean through | Passed at that point | Minimum setup | Next faster point | Passed there |
|---|---:|---:|---:|---:|---:|
| Prepared byte | 5.556 MHz | 12/12 | 7.891 ns | 5.882 MHz | 7/12 |
| Increment | 5.556 MHz | 48/48 | 5.391 ns | 5.882 MHz | 38/48 |
| CRC-8 of one byte | 2.564 MHz | 48/48 | 51.711 ns | 2.632 MHz | 42/48 |

The first two cases require 5 ns setup and hold. CRC requires 50 ns. On the [3,384 common points](../results/build7/spi.json), the 40 MHz four-engine design passed 2,772 and the final 50 MHz design passed 3,020. All 2,496 inside the older clean ranges stayed clean. Outside them 249 points improved and one regressed. At 6.25 MHz the slow model returned the correct `01` for `00` with 4.211 ns setup at the 18.751 ns offset. That missed the required 5 ns.

**How fast can I rely on the CRC reply?** The [response bound](../experiments/build7/certificates/) allows 159.227 ns for the reply. Adding 50 ns of setup gives a minimum half period of 209.227 ns, or about **2.39 MHz** at 50% duty under the stated assumptions. All 48 sampled cases passed at **2.564 MHz**. At that rate the calculation leaves only 35.773 ns for setup, so the test result extends beyond the bound.

The independent decoders agreed on 13,723 original transactions and 336 additional CRC cases. At a 350 ns half-period, retries after all 44 abort positions succeeded in every corner. The fixture rejected missing release, missing retry and wrong CRC controls.

**Which bit was late?** At 2.632 MHz I [checked the individual bits](../experiments/spi-replies/). The first bit met setup in every reply. All six misses came later. In a [separate 95-word program](../experiments/spi-replies/pilot/) I changed when the engine checked the clock. All 48 cases then passed at that rate. The table and bound above still describe the original program.

## UART is one frame per arm

The programs alternate two- and three-clock bit intervals to average 20 Mbaud. All 861 receive cases met expectations, including 123 bad stop bits and 672 tests with ±2% peer speed error. Six consecutive transmitted bytes per corner yielded 162 correct decodes across sample offsets and clock variations. At 50 Mbaud the integer receiver passed 189/189 matched cases but only 577/672 with ±2% peer error.

## Modbus RTU

The earlier two-engine firmware times later bytes from the first edge. At 19,200 baud a 4.00 µs gap before the CRC passed and 4.74 µs produced silence. The next normal request succeeded. Both 4.74 and 4.76 µs were silent on RTL. The [50 MHz gap and recovery records](historical-replays.md#modbus-at-50-mhz) identify the tested cases on each model. The separate [199-word receiver](../examples/build7/README.md) resynchronizes on each character and handled its 4.75 µs trial. Both request sweeps are functional simulations.

- [Check the recordings](current-release.md)
- [Results by origin](results.md)
