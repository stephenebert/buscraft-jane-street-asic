# Can the time registers advance between I²C reads?

The [earlier DS1307 exercise](../live-reload/) used four RAM bytes.
This separate experiment uses new firmware on the same four-engine RTL.
The host sets and reads the three time registers over I²C. The engines
keep time between transfers without further loader requests.

| Time written | Next read after a tick | What this checks |
|---|---|---|
| 12:34:59 | 12:35:00 | Carry into minutes |
| 12:35:59 with halt set | 12:35:59 with halt set | Seconds byte stays D9 hex |
| 09:59:59 | 10:00:00 | Both carries and BCD 09 to 10 |
| 23:59:59 | 00:00:00 | Hour wrap. The following tick gave 00:00:01 |

The [testbench](rtc_tb.sv) clocks the top at 50 MHz. It checks each
write by reading it back and reads 12:34:59 again partway through the
first interval. It monitors output enables and counts core clocks
between consecutive rising edges on UIO4. The [full run](results.txt)
uses a one-second interval of 50,000,000 clocks.

## Where the tick comes from

The [three programs](firmware.py) use the ordinary loader. Engine 0
serves address 68 hex on UIO0 (SDA) and UIO1 (SCL), using 111 words.
Each write starts at pointer zero and sends seconds, minutes and hours.
Each read sets the pointer, repeats START and reads all three bytes.
The fixture uses nominal 100 kHz with extra setup gaps between bytes.

Engine 1 spends 250 passes of 199,999 clocks plus 250 clocks of
overhead per UIO4 pulse. This divider takes 57 words. Engine 2 watches
UIO4. Its 79 words check the halt bit in the seconds register and
increment packed BCD in shared SRAM words 0 through 2. The divider
keeps running through writes and while the halt bit is set.

I kept the reads and writes away from ticks. The updates span several
stores, so this exercise does not establish coherent reads across a
rollover. It covers valid 24-hour inputs and the specific transaction
shapes above. It omits date registers, oscillator behavior, clock
accuracy, battery operation and physical timing.

## Repeat the simulation

From the repository root use Python 3.11+, Verilator with timing support
(tested with 5.053 devel), make and a C++20 compiler. Choose a fresh
output directory. The shorter run changes only the divider program to
use 250,000 clocks per tick, or 5 ms.

~~~sh
python3 -B experiments/ds1307-time/run.py --out build/rtc
python3 -B experiments/ds1307-time/run.py --quick --out build/rtc-fast
~~~
