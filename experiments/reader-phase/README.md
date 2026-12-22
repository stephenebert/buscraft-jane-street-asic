# What if the reader raises the clock a little earlier?

I moved each of the 178 pulses in the [HX711 replay](../matched-reader/)
through 20 positions relative to the core clock. All four engines ran.
With 6–10 ns on the way in and 10 ns back, the reader got every data
bit right at 100 ns. I then looked at the frame with 25 ns extra delay
on the way in. Some of those bits were still changing after the deadline.

| Model | Runs | Correct at 100 ns with usual delays | Latest change | Late with 25 ns extra |
|---|---:|---:|---:|---:|
| RTL | 20 | 2,880 of 2,880 | 79.808 ns | 22 of 480 |
| Fast gates | 1 | 144 of 144 | 81.559 ns | 3 of 24 |
| Typical gates | 1 | 144 of 144 | 82.557 ns | 3 of 24 |
| Slow gates | 1 | 144 of 144 | 84.403 ns | 3 of 24 |

Each pulse starts 0.5, 1.5, …, or 19.5 ns after a rising core edge.
The sequence advances one position per pulse. Each RTL run starts one
position later, so every individual pulse visits all 20 positions. The
falling edge moves with the rise to preserve the high time. Each
delay model uses just the first sequence. The core clock retains the
original variation in period.

Six frames contribute 144 data bits per run, 87 of which need an edge.
The latest change in the table is the longest of those trips from
clock launch to returned data. The extra delay applies only to frame 6.
With routed delays, bits 2, 4 and 22 of that frame were late. Across
all runs every bit was right 1 ps before the clock fell.

On every run the checker caught the one stale word in frame 4, the SPI
host received 55 correct CRCs and the UART sent all 110 bytes in order.
Between 61 and 62 of the 87 changes per run occurred entirely within
both an SPI transfer and a UART byte.

## Repeat the check

From the repository root with Python 3.11 or later, the first command
rebuilds the schedule and checks the [recordings](captures.tar.xz) against
the [saved results](results.json). The other two use Icarus Verilog 14
and need fresh output directories. For the third, use the
[physical kit](../../docs/current-release.md#get-the-review-package).

~~~sh
python3 -B experiments/reader-phase/sweep.py
python3 -B experiments/reader-phase/sweep.py --out build/reader-phase --jobs 2
python3 -B experiments/reader-phase/sweep.py --out build/reader-delays --jobs 3 \
    --physical /path/to/Buscraft-physical.zip
~~~

I repeated all three gate runs with the [clock-wire check](../timing-runs/).
The slow peak moved from 84.068 to 84.403 ns. The three late bits stayed the same.
The [delay adapter](../matched-reader/replay.py) uses maximum delay tuples
and nominal interconnect. It omits five SRAM timing-check sections.
Icarus skips another 3,044 per view. These digital samples leave gaps
between phases. They give no worst-case bound or measurement of pad
delay, clock capture probability or metastability on silicon.
