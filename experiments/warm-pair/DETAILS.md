# What I ran

I [wrote down the predictions](plan/PREDICTIONS.md) and [hashed them](FREEZE.sha256) before booting Linux against Buscraft. I already knew the checksum arithmetic. The timestamp is local. I recorded [additional controls](supplemental/EXPECTATIONS.md) and [another driver test](current/PLAN.md) separately after seeing the first results.

## Where I connected the second sensor

I used the [Linux 1-Wire drivers in ARM64 guests](linux/README.md). I set `wire.search_count=1` to keep Linux's device list at one entry. Both guests could have found more than one device. I deliberately kept them from searching again.

Linux 5.6.0 finished discovery after slot 201. Linux 7.3.8 also checked power and resolution and finished after slot 436. In both runs I connected B just before reading A's `w1_slave`. The [relay](linux/slot_master.c) passed resets and individual bits between QEMU and the 50 MHz RTL. Guest time between requests didn't advance the simulation.

Each program took 460 instructions. The IDs came from the [earlier recording](../shared-wire/). I chose the temperatures and limits. The programs update the alarm flag on Convert T and return fixed readings. I assumed external power, an ideal pull-up and a completed conversion at read time. I didn't model contact bounce, analog rise times or conversion delay.

## What the gates repeated

I replayed the controller's requests and switch positions from reset on the original routed Build 7 design. The gates generated their own responses. Linux ran live only against RTL.

| Run in `recordings.zip` | Samples per delay corner, including resets | Source |
|---|---:|---|
| `runs/old` | 332 | Linux 5.6.0 |
| `runs/new` | 670 | Linux 7.3.8 |
| `runs/pair` | 117 | Separate controller, 21 and 34 °C |
| `runs/zero` | 117 | Separate controller, one sensor at 0 °C |

Use the prefixes `fast_`, `typ_` and `slow_` for the replays. In each folder, `requests.txt` contains the inputs. The last three columns of each SLOT line in `sim.log` give the sampled wire, output enables in hex and start time in picoseconds. The [audit](audit.py) also reads the pin transitions in `pins.csv`. All 3,708 samples matched the RTL, including the output enables at the sample. Pin transitions can occur at different times between samples.

I [checked the rise and fall delays on one clock wire](../wire-delay/) in every replay. I measured 116/104 ps, 156/134 ps and 223/194 ps in the fast, typical and slow simulations. I used nominal interconnect and behavioral SRAM. The timing files omit five SRAM check sections. Icarus skipped 3,044 timing checks per run. I have no board measurements.

## Twelve more Linux boots

For each kernel I tried A alone, B alone, both present at discovery, B connected first, the one-count change and a single sensor at zero. With both sensors present from the start, both kernels addressed each one by ID and returned the two correct readings. Connecting B first still gave me zero on 5.6.0 and gave me B's 34 °C on 7.3.8. See `supplemental/results.json` for all 14 reads.

I also [calculated](check_extra.py) the combined reply for every pair of distinct whole degrees from 6 through 34 with the same limits and configuration. Of 406 pairs, 13 passed the checksum. Eleven gave the cooler reading. Only 8 with 21 and 21 with 34 gave a third temperature. Both gave zero. I didn't boot Linux 406 times. The count says nothing about how often two sensors would answer together on a board.

## Another driver

The [mainline 1-Wire helper](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/w1/w1_io.c#L387-L402) still skips the ID when Linux knows of only one device. The [DS2438 driver](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/w1/slaves/w1_ds2438.c#L61-L132) calls that helper. I tried the same connection sequence with [different firmware](current/firmware.py) and that mainline snapshot in QEMU against RTL.

I set A to 30 °C and B to 33 °C. The driver reports units of 1/256 °C. Alone, the two gave me 7680 and 8448. With both present during discovery, I got both values back by ID. If the second sensor joined after discovery, the temperature file returned two bytes, a zero and a newline, in either order of connection.

```text
A                    0f 00 1e 39 01 00 00 00 4a
B                    0f 00 21 39 01 00 00 00 83
Both together        0f 00 00 39 01 00 00 00 02
One at 0 °C          0f 00 00 39 01 00 00 00 02
```

I changed the stored voltage on both sensors from 3.13 V to 3.14 V. The two temperature bytes stayed at zero, but the combined checksum was `04` instead of `4c`. After three attempts I got an I/O error. Compare `current/runs/ab/linux/sysfs.log` and `current/runs/near/linux/sysfs.log`. The [checker](current/verify.py) covers all seven boots and 3,348 slots.

Each 485-instruction program handles the search, selection, temperature conversion command and page-zero recall and read used here. I chose the page contents in advance. I haven't run this follow-up on gates or seen this happen on a physical sensor.

## File checks and reruns

The [one-command check](README.md#check-the-recordings) needs no external downloads. The ZIP includes the raw requests, pin traces, guest logs, firmware images and build records. I shortened local paths in the build commands and simulator logs and updated the log hashes in `complete.json`. The original hashes are in `original.sha256`. The per-run input records refer to the original build and harness files.

For a new simulation, use a scratch copy of the repository. The [guest instructions](linux/README.md) cover the kernels and relay. The [build script](sim/build.py) needs Icarus Verilog with interconnect support and the external timing kit in `BUSCRAFT_TIMING_KIT`. Use the [listed inputs](../../results/build7/census/delay-inputs.json) including the routed netlist, models and adapted delay files. Set `IVERILOG` and `VVP` to the executables if needed. I kept the kernel images, compiled simulators, cell libraries and delay files out of the ZIP.

From `experiments/warm-pair`, the following commands build the models and run the two Alarm Search controls on RTL.

```sh
python3 -B firmware.py
python3 -B current/firmware.py
python3 -B sim/build.py
python3 -B trial.py pair pair rtl
python3 -B trial.py zero zero rtl
python3 -B audit.py pair zero
```

With the guests built, run `python3 -B trial.py old old rtl` and `python3 -B trial.py new new rtl`. To replay a completed RTL run, use a new output name, for example `python3 -B trial.py slow_old old slow`. The extra Linux cases use [extras.py](extras.py) and [current/run.py](current/run.py). Each run needs an unused output directory.
