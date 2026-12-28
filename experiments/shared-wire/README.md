# Which thermometer did I unplug?

I found [a recording of an STM32 looking for two DS18B20 thermometers](https://github.com/sigrokproject/sigrok-dumps/tree/0ad13477abc959d37fc9a5acbd23901c371c9c76/onewire/ds18b20) on one wire. The description gave me both IDs. I wanted to see whether Buscraft could pick them up just by listening.

I played the first two searches to engine 2 in simulation. Each time the controller picked a bit of the ID, engine 2 saved the bit. After 31.323 ms I stopped the recording. Engines 0 and 1 took one ID apiece from shared memory and answered Linux on the same simulated wire. I didn't copy either ID into a program.

I booted Linux four times without resetting Buscraft. Here's what showed up in `sysfs`.

| Connected | IDs Linux reported | Log in [recordings.zip](recordings.zip) |
|---|---|---|
| Both | `28-011627f794ee`, `28-0216255487ee` | `runs/real2/linux3/sysfs.log` |
| Second only | `28-0216255487ee` | `runs/real2/linux2/sysfs.log` |
| First only | `28-011627f794ee` | `runs/real2/linux1/sysfs.log` |
| Neither | None | `runs/real2/linux0/sysfs.log` |

## What changed at bit 17?

The first 16 bits of the two IDs agree. For each bit Linux asks two questions. Does anyone have a zero here? Does anyone have a one? A thermometer pulls the wire low to say yes.

At bit 17 the wire went low twice. Linux picked zero and the second thermometer went quiet. When I disconnected the first thermometer, only the second question got a yes. Linux picked one. Playing back the original answers would have given Linux the same two yeses.

In `runs/real2/sim.log`, compare slots 58–60 with 460–462. The last three columns give the sampled bit, the output enables in hex and the start time in picoseconds. The two replies went from `0 01` and `0 10` to `1 00` and `0 10`. The [bench](bench.sv) joins two pins, UIO0 and UIO4, outside the simulated chip. Each engine can pull its own pin low or let go.

## Check the recordings

Run the [verifier](verify.py) from the repository root with Python 3.11 or newer. It uses the standard library and the Buscraft assembler.

~~~sh
python3 -B experiments/shared-wire/verify.py
~~~

The verifier assembles all three programs, decodes the IDs from the [recorded pulse lengths](data/train.txt) and [checks](check.py) the pin changes against Linux's requests, console and device list. It checks both pins separately. In one of [five bad copies](negative.py) I made the losing engine pull low at the same time as the winner. The voltage on the wire looked right. The check still caught the extra driver.

To compare all 404 low/high intervals with the original, save [2xds18b20.sr](https://github.com/sigrokproject/sigrok-dumps/blob/0ad13477abc959d37fc9a5acbd23901c371c9c76/onewire/ds18b20/2xds18b20.sr) from sigrok and add `--capture 2xds18b20.sr` to the command. [The decoder](prepare.py) checks the file hash and uses samples 100,000 through 131,322, including the gap between searches. I used 1 MHz from the file and acquisition command. The description also mentions 8 MHz.

## What the programs knew

I [wrote down the rules](SCORE.md) before opening the capture. I knew the IDs. The [listener](firmware.py) expects two complete 1-Wire Search ROM commands. In each round it skips the two replies and samples the controller's choice. After 64 choices it has one ID. It stores eight bytes per ID in shared memory. I loaded all three programs before playing the recording. The listener uses 204 instructions and each responder uses 279. I stopped at discovery. I never asked for a temperature.

My [first responder](debug/v1.py) mistook the end of its own presence pulse for the start of a command. Linux saw a device, got no answer to either question about the first bit and started over. I stopped both runs (`real1` and `control1`). I added one instruction to wait until the synchronized input went high and repeated both tests.

In [the live runs](trial.py), Linux 7.3.8 ran in QEMU against the RTL. The unmodified Linux 1-Wire code chose each bit. My [kernel module](linux/slot_master.c), [guest](linux/guest.c) and [adapter](linux/adapter.py) passed resets and individual bits back and forth. Simulation time stopped between requests. The thermometer driver was disabled.

A second controller found both IDs in reverse order using 81 microseconds per bit instead of 70. I repeated all four Linux boots and the reverse search with a made-up pair of IDs that first differed at bit 56 (`control2`). The same three programs worked for both pairs.

## What ran on the routed gates?

I replayed the recording and then just the requests from the first two Linux boots. The routed gates had to produce every reply again. Each replay started from scratch. All six matched the RTL.

| Cell delays | Both, 402 requests | Second only, 201 requests | Clock wire rise / fall (ps) |
|---|---|---|---|
| Fast | `fast3` | `fast2` | 116 / 104 |
| Typical | `typ3` | `typ2` | 156 / 134 |
| Slow | `slow3` | `slow2` | 223 / 194 |

I [checked one clock wire](../wire-delay/) in each run. I used nominal interconnect and behavioral SRAM. The timing files omit five SRAM timing-check sections and Icarus skipped 3,044 checks per run. Linux ran live only against RTL. I have no board measurements.

The offline command checks saved results. The archive includes the guest logs, requests, pin traces, program images, build records and both stopped attempts. I shortened machine paths in the build commands, two tracebacks and simulator logs and updated the affected file hashes. `original.sha256` keeps the earlier hashes. I replaced the local timing directory in the archived build script with `BUSCRAFT_TIMING_KIT`. The build scripts and harness document the original setup. The kernel image, compiled simulators, cell models and delay files are external to the archive. The kernel module and guest use [GPL-2.0-only](../robust_trigger/LICENSE.GPL-2.0).
