# When Buscraft drives the clock

In the first set of tests I ran the same programs on the 50 MHz RTL and the final hosted gate netlist. The two models produced identical pin recordings in **20 paired trials**. Some trials intentionally cause errors. Matching the two models says they behaved alike, even when the firmware got the answer wrong.

| Role | What the peer did | What Buscraft did |
|---|---|---|
| [SPI controller, 9 trials](../experiments/build7/spi_uart/#spi-controller) | Changed the reply between runs, then disturbed one bit during the high phase. | Drove a 2.5 MHz clock within each byte. The 59-word program held select low for 32 clocks and saved four received bytes. |
| [I²C controller, 8 trials](../experiments/build7/i2c_controller/) | Answered at address `48`, stretched the clock or withheld an acknowledgement. | Wrote register pointer `12`, issued a repeated START, read three bytes and generated STOP in 578.68 µs. Stretching extended the exchange to 589.48 µs. |
| [Full-duplex UART, 3 trials](../experiments/build7/spi_uart/#simultaneous-full-duplex-uart) | Started a separate 1 Mbaud 8N1 stream 377 ns after the first outgoing start bit. | Two engines sent and received four frames each. Corresponding frames overlapped for at least 9.623 µs out of 10 µs. A bad final receive stop bit faulted only the receiver. |

## All four SPI modes

I changed the idle clock level and the sampling edge in [four versions of the same controller](../experiments/build7/spi_modes/). Each used 59 or 60 words on one engine. It sent `03 AC 70 4D` and received `5C E2 81 36` under one select. The clock ran at 2.5 MHz within bytes. The interval between samples across a byte boundary was 480 or 520 ns.

All [24 RTL and functional gate pairs](../results/build7/spi_modes/result.json) agreed on each wire and timestamp. Six pairs grouped simultaneous changes differently in the raw files. All [12 normal bursts with propagation delays](../results/build7/spi_modes_delay/result.json) returned the right bytes across four modes and three corners.

**What if the target is late?** I made each bit arrive 40 ns after its sampling edge. Every mode stored `AE 71 40 9B` without raising an error. The first sample saw a pull-up and the rest saw the preceding bit. Only the normal bursts used propagation delays.

## A 400 kHz register read

I kept the same target and changed the firmware on one engine. The [208-word program](../experiments/build7/i2c_fast/) wrote `12`, repeated START and read `69 A3 5C`. Changing only the reply gave `00 FF 87` in memory. With a 403 ns target response, the first exchange took **142.20 µs** from START to STOP, or **156.72 µs** when the target stretched the clock. All three target rejections led to STOP, released pins and a fault.

My first version waited for the clock to rise and resumed on the next internal clock tick. After a stretch, the next two rising edges could be too close together. I added one 20 ns cycle only when the target held the clock low. The ordinary bit period stayed at 2,500 ns. Across 21 RTL release times, the shortest interval immediately after a stretch rose from **2,481 to 2,501 ns**. On functional gates all 21 returned the right bytes. When the target released SCL exactly on a sampling edge, STOP came 20 ns earlier than on RTL. The other 20 recordings matched exactly.

The [delayed traces](../experiments/build7/i2c_fast/#what-changed-with-propagation-delays) reproduced the original miss at all three corners. With the conditional wait, all six reads passed. The first interval after stretching measured 2,517.040–2,517.090 ns.

The [18 paired trials](../results/build7/i2c_fast/result.json) compare three firmware versions across six cases each. They are separate from the original 20 above. Only the two reads used [delay annotation](../results/build7/i2c_fast_delay/result.json). The pull-ups are ideal. I did not measure a physical bus or establish full Fast-mode compliance.

## Why read back a byte if the pins look right?

I sent `9F` over SPI. A rising-edge decoder saw `62` on the return wire. I inverted the first bit between 60 and 180 ns after the rising edge, when the clock was still high. The original 17-word program sampled 140 ns after the edge and stored **`E2`**. The 18-word version moved the input instruction earlier to account for the two clocks in the input synchronizer. It stored **`62`** on the very same waveform. The four-byte version uses the earlier schedule too.

On I²C, both original single-byte programs released the lines without STOP when the target declined a transfer. The 135-word combined program generated STOP before reporting the rejected read address. The controller’s own NACK at the end of a successful read is intentional.

In a [separate phase test](../experiments/build7/i2c_controller/#sampling-edge-diagnostic), the target changed data exactly on a core clock edge. The models disagreed by 20 ns on 49 rows but returned the same bytes and completed STOP at the same time. Moving the input 3 ns to either side restored exact agreement. The original 20 trials used digital peers and functional gates without propagation delays. They establish no electrical margin or maximum rate.

## Replay from the checkout

From the root of the [tagged checkout](current-release.md#check-the-tagged-checkout), run these checks for all four SPI modes and the faster I²C read. They check saved pins, loader reports and delayed runs. Add `--decode` to either `.check` command to run sigrok locally using the image below.

~~~sh
python3 -B -m experiments.build7.spi_modes.check
python3 -B -m experiments.build7.spi_modes.delays
python3 -B -m experiments.build7.i2c_fast.check
python3 -B -m experiments.build7.i2c_fast.delays
~~~

### Original 20 trials

Use Python 3.11 or later in the same checkout. These checks decode the saved pins, compare loader results, reject 76 altered records and check the [saved sigrok annotations](../results/build7/controller-decode.json) against the exact capture hashes. The last command reports a fresh external decode as skipped.

~~~sh
python3 -B -m experiments.build7.spi_uart.check
python3 -B -m experiments.build7.i2c_controller.check
python3 -B -m experiments.build7.controller_decode
~~~

To rerun the unmodified SPI, I²C and UART decoders, first build the [pinned sigrok image](../experiments/build7/census/external/README.md#reproduce-from-the-repository-root). Then run the following command. The decoder sees only the resolved pins. It cannot tell you which byte an engine saved.

~~~sh
python3 -B -m experiments.build7.controller_decode --decode
~~~

The [SPI and UART fixture](../experiments/build7/spi_uart/#replay-and-regeneration) and [I²C fixture](../experiments/build7/i2c_controller/#replay) explain how to regenerate the recordings with Icarus and the physical ZIP. For an example where the resolved bus hides a transmitter error, see [CAN with separate transmit and receive pins](../experiments/build7/can_transceiver/).
