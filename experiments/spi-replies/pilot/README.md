# Nine more checks made the reply earlier

**Original recordings, cell delays only.** I found a [wire delay problem](../../wire-delay/) in my simulator. In the [repeat at 2.632 MHz](../../pin-deadlines/) the original program passed 46 of 48 and the revised one passed all 48. Minimum setup was 45.056 and 51.306 ns respectively. I kept the earlier results and commands below for comparison.

At 2.632 MHz there are exactly 19 engine clocks per SPI bit. The engine
checks for a falling clock every other tick. If it looks one tick too
late, the reply loses 20 ns of setup. That was enough to miss the
[host’s deadline](../).

I changed the [firmware](firmware.py) in two places. Each high request
bit used to cost one extra tick for an XOR. With an extra chip-select
check after the XOR it costs two, so a one and a zero leave the engine
checking the clock on the same alternating ticks. I also put a check
after the host samples the first reply bit. It takes the same time as
the loop branch after subsequent bits.

The experiment uses 95 words. Turning off the nine additions reproduces
the original 86 words exactly. Both programs check for deselection
before shifting and use the same watchdog.

## What changed at the host

| Clock half period | Original passes | New passes | Original least setup | New least setup |
|---:|---:|---:|---:|---:|
| 190 ns | 42/48 | 48/48 | 45.391 ns | 51.641 ns |
| 195 ns | 48/48 | 48/48 | 51.711 ns | 51.641 ns |

Setup and hold both had to reach 50 ns. The new program’s shortest
hold was 285.719 ns. I used the same four requests, four offsets and
three propagation models as in the [original recordings](../).
I reran the original program at 190 ns with the slow model. All 16
bytes and their minimum setup and hold times matched the earlier run.

I chose the schedule after seeing those misses. The smallest margin at
190 ns was 1.641 ns, and the 195 ns minimum fell slightly. This pilot
shows a way to meet a particular host schedule. It gives no guarantee
for other phases or rates. The [original timing bound](../../build7/certificates/)
covers the 86-word program only.

## Check the evidence

Use Python 3.9 or later from the repository root. This command decodes
the [saved pin events](delays.zip) and checks their [results](delays.json)
against both assembled programs and the registered delay models.
The original logs call the timing fixture `lab.sv`. I renamed it
[`timing.sv`](timing.sv) here and shortened local paths in the logs.

~~~sh
python3 -B experiments/spi-replies/pilot/delays.py
~~~

I tried more inputs on RTL without cell delays. Both programs passed
the [same tests](rtl.json) with 10 ns on each wire.

* At 190 ns I tried all 256 request bytes at four offsets. The least
  setup rose from 50.001 to 62.501 ns. On four requests at 40 offsets
  spaced 0.5 ns apart it rose from 50.001 to 60.001 ns.
* At 195 ns both programs reached a minimum of 55.001 ns over the same
  40 offsets. I also tried 200, 210, 225 and 350 ns on the original
  four offsets and four requests.
* I repeated the [44 interruptions](crc_abort_tb.sv) at 190, 195, 350
  and 1,600 ns. Each program released the line and answered all 176
  retries. The host waited 1.6 µs to try again. I did not repeat the
  interruption sweep with cell delays for the new program.

To run the RTL tests, use Icarus Verilog and a fresh output directory.

~~~sh
python3 -B experiments/spi-replies/pilot/run.py --out build/spi-pilot
~~~

For fresh gate simulations use the [physical kit](../../../docs/current-release.md#get-the-review-package)
and Icarus with interconnect support. I used Icarus 14. The command
rebuilds the registered delay models and compares each pin event.

~~~sh
python3 -B experiments/spi-replies/pilot/delays.py \
  --physical /path/to/Buscraft-physical.zip --out build/spi-delays --jobs 2
~~~

The [fixture](timing.sv) uses the public loader. I count these
original runs as tests with cell delays only. The adapter removes five SRAM
timing-check sections and Icarus skips 3,044 further sections per run.
I measured setup and hold at the simulated host. I have no board data.
