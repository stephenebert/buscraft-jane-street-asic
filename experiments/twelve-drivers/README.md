# What if I don't pick the drivers?

I picked the [first 27 Linux drivers](../../evidence/README.md#one-missing-ack). I wanted to know how much of my test I'd have to rewrite for the next one.

I listed [24 more I²C temperature drivers](freeze/pool.txt) and let [a public draw](draw.json) pick 12. I set the bar at ten. **Eleven passed.** I used one 124-word checker. Across the twelve copies, only eight byte positions varied.

## Two readings I went back to check

On the sixth sample I had the sensor withhold the ACK for its read address. My virtual adapter returned error −121. Nine of the eleven drivers passed the error back to me. These two gave me a temperature.

| Driver | Previous read | Sixth read without the fault | Sixth read with the fault | Next good read |
|---|---:|---:|---:|---:|
| ADM1029 | 20 °C | 26 °C | **−121 °C** | 26 °C |
| EMC2103 | 20.5 °C | 26.5 °C | **20.5 °C** | 26.5 °C |

The ADM1029 never sent a temperature byte on that read. I found the number in my own [adapter](linux/guest.c#L88). The Linux 7.3.8 driver assigns the result of `i2c_smbus_read_byte_data` straight to a signed byte in its temperature array. It marks the cache valid and multiplies by 1,000. The read of `temp1_input` succeeded and printed `-121000`. A different adapter error could give a different temperature.

I'd have believed the 20.5 °C from the EMC2103. The driver logged `reg 0x00, err -121` and returned from the register read before it could replace the old value. Linux marked the cache valid and returned the previous temperature.

To follow both through [the recordings](recordings.zip?raw=true), open `cases/adm1029/gates-challenge/` and `cases/emc2103/gates-challenge/`. Look for transfers 78 and 77 respectively in `exchanges.jsonl`, then `MATRIX_SAMPLE 6` in each `linux-console.log`. The corresponding `gates-clean` directories have the controls. In the Linux 7.3.8 source, see `drivers/hwmon/adm1029.c` lines 129–146 and 159–164, and `drivers/hwmon/emc2103.c` lines 73–98 and 146–181. I haven't checked whether anyone has since fixed either driver.

## What the checker knew

Each stock Linux 7.3.8 driver got four ARM64 QEMU boots, with and without faults on both RTL and routed functional gates. A [virtual I²C adapter](linux/fixture.c) passed each request to the simulation and waited for the reply. I asked for seven readings per boot.

| Sample | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| Expected value | A | B | B | A | A | B | B |
| Sensor in the fault run | A | A again | B | A with one bit flipped | A | No ACK | B |

[Engine 0](design/target.py) played the sensor. [Engine 1](design/watch.py) watched SDA and SCL. A pulse on a third pin, UIO2, marked the first transfer of each sample. I gave the checker just the expected sequence, A B B A A B B, for both runs. The numbers I changed in the checker were the two address bytes, the register, the read length and up to four bytes for A and B.

A rule that complained whenever a reading repeated would have failed the clean run on sample 3. The checker has to know which reading is due. On the first mismatch it raises UIO5 and leaves it high until the next sample.

## All twelve in draw order

The numbers below are what Linux gave me in °C. “Error 121” means the read failed. The two values in the first column of readings came from the clean run. The rest came from the fault run. Click a driver to see the register choices, expected values and datasheet.

| Driver | Clean A / B | Stale | Bit flip | Missing ACK | Recovery |
|---|---:|---:|---:|---:|---:|
| [MAX6697](first/max6697/entry.json) | 20 / 26 | 20 | 52 | Error 121 | 26 |
| [ADM1029](first/adm1029/entry.json) | 20 / 26 | 20 | 52 | −121 | 26 |
| [LTC2991](first/ltc2991/entry.json) | Failed | — | — | — | — |
| [EMC2103](first/emc2103/entry.json) | 20.5 / 26.5 | 20.5 | 52.5 | 20.5 | 26.5 |
| [MAX31760](first/max31760/entry.json) | 20.625 / 26.375 | 20.625 | 52.625 | Error 121 | 26.375 |
| [TMP513](first/tmp513/entry.json) | 20.25 / 26.5 | 20.25 | 84.25 | Error 121 | 26.5 |
| [STTS751](first/stts751/entry.json) | 20 / 26 | 20 | 52 | Error 121 | 26 |
| [ADT7410](first/adt7410/entry.json) | 20.125 / 26.25 | 20.125 | 84.125 | Error 121 | 26.25 |
| [EMC1812](first/emc1812/entry.json) | 20 / 26 | 20 | 52 | Error 121 | 26 |
| [LM95234](first/lm95234/entry.json) | 20 / 26 | 20 | 52 | Error 121 | 26 |
| [MCP9982](first/mcp9982/entry.json) | 20.5 / 26.5 | 20.5 | 52.5 | Error 121 | 26.5 |
| [LTC2990](first/ltc2990/entry.json) | 20 / 26 | 20 | 20 | Error 121 | 26 |

**LTC2991** bound and made four setup writes in every boot. I asked for `temp1_input`. Linux enables that remote channel through a firmware property my fixture didn't supply. The internal sensor is `temp5_input`. I left the test alone and counted it as a failure.

**LTC2990** still read 20 °C after the flip. The first byte changed from `81` to `a1` in hex. The temperature calculation ignores that bit. The checker saw it on the wire.

**STTS751** read the register twice during both the stale and flipped samples. I counted one alarm per sample. The [sample log](samples.csv) shows 35 affected reads across 33 faulty samples on each model. All 33 raised the alarm. None of the 121 clean samples did. That's seven controls and four good readings in the fault run for each of eleven drivers. All 24 pairs of pin recordings matched across 742 transfers per model.

## How I drew the twelve

I left out the [original 27](freeze/excluded.txt) and chose drivers likely to use a one-byte pointer and a one- or two-byte temperature read. I saved the [rules](freeze/rules.md), list and [round number](freeze/round.txt) locally before [quicknet round 35028461](https://api.drand.sh/v2/beacons/quicknet/rounds/35028461). Anyone can repeat the [draw](freeze/draw.py). The local freeze has no independent public timestamp.

I asked for one profile per driver, all for the same sensor program. Each time I gave the [AI tool](../../README.md#firmware-authors) the [same instructions](authors/brief.md) and access to the datasheet and Linux source. I kept the [first submission](first/) for each driver. I finished testing the common firmware after the draw and locked it before running Linux. A synthetic test caught a problem waiting for the next request after a NACK. I fixed it before the first boot.

An unrelated ISA probe stopped the first twelve boots before any I²C traffic. I kept those logs and disabled three unrelated ISA initializers for all 48 scored boots. The guest slept 8.1 seconds before each read. Guest time kept advancing while the simulator worked, so the readings were much farther apart than I'd planned. I wouldn't use those times to measure the cache lifetime or the speed of the bus.

## Check it here

From the repository root with Python 3.11 or later, run

~~~sh
python3 -B experiments/twelve-drivers/verify.py
~~~

The [offline check](verify.py) uses the standard library. It repeats the draw, assembles the programs, decodes the pins and checks the Linux readings against the profiles. To follow one stale reading from the wires to Linux, [start with transfer 3](PROVENANCE.md).

With Icarus Verilog on your path, [replay the requests](replay.py) against the RTL. To run the functional gates instead, give it the [physical archive](../../docs/current-release.md) from the release.

~~~sh
python3 -B experiments/twelve-drivers/replay.py --jobs 4
python3 -B experiments/twelve-drivers/replay.py --jobs 4 --gates /path/to/Buscraft-physical.zip
~~~

The replay sends the recorded controller requests back through the pins. It checks every reply, alarm and pin transition. The [Linux fixture](linux/) explains how I ran the live guests. All the chip results here are simulations.
