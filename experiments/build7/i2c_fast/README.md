# Reading three registers at 400 kHz

The [earlier controller](../i2c_controller/) reached 98.81 kHz. I kept the 50 MHz
chip, pin assignments, loader and simulated target. One engine now schedules a
normal bit in 125 clocks. The [test plan](PLAN.md) includes the first miss and
the two repairs I tried.

## Why a stretch costs an extra cycle

One bit takes 70 clocks low and 55 high. Ordinarily the controller decides when
SCL rises. If the target holds SCL low, its release can fall between two of the
engine's 20 ns ticks. The first program resumed on a tick and sometimes left
less than 2,500 ns until the next rising edge. The bytes still decoded correctly.

I swept the target's response from 390 through 410 ns after SCL fell, in 1 ns
steps on RTL. This covers one full clock, counting both endpoints. The target
also drove SCL low for 15.5 µs on the first returned bit. I checked every pair
of adjacent rises, including the extra rises for repeated START and STOP.

| Firmware | Words | Ordinary bit | First interval after release at 403 ns | RTL runs below 2,500 ns |
|---|---:|---:|---:|---:|
| Original fast program | 166 | 2,500 ns | 2,497 ns | 20/21 |
| Extra clock on each data and ACK low phase | 166 | 2,520 ns | 2,517 ns | 0/21 |
| Wait only if SCL is still low | 208 | 2,500 ns | 2,517 ns | 0/21 |

The [selected firmware](firmware.py) checks the synchronized SCL input three
clocks after release. If low, it waits for high and adds a clock. On RTL the shortest
post-stretch interval rose from 2,481 to 2,501 ns.

I then repeated all 21 release times on functional gates for the selected
program. All pin and loader values matched in order. The timestamps matched
in 20 cases. At exactly 400 ns the target released SCL on a sampling edge.
The following interval measured 2,520 ns on RTL and 2,500 ns on gates.
STOP came 20 ns earlier on gates. Completion and the loader reports came
80 ns earlier. Neither model produced a short period. This coincident input
cannot establish how a physical synchronizer would behave.

## What was on the wires?

UIO0 carries SDA and UIO1 carries SCL. The target's seven-bit address is
`48` in hex. A normal read put these bytes on the bus.

~~~text
START  90 ACK  12 ACK  repeated START  91 ACK  69 ACK  A3 ACK  5C NACK  STOP
~~~

The controller leaves the first two received bytes in a 16-bit register and
the third in RX until STOP. That keeps SRAM arbitration outside the clocked
transfer. The loader then reads all three stored values. Changing only the
target contents gave `00 FF 87`. I also stretched a normal read and rejected
the write address, pointer and read address separately. Each rejection ended
in STOP, two released lines and a fault. The last NACK in a successful read
comes from the controller.

* [Functional recordings](../../../results/build7/i2c_fast/result.json) cover
  three images and six cases per image. All 18 RTL and routed gate pairs matched
  byte for byte. The 403 ns stretch case also belongs to the timing sweep.
  The gate sweep adds 20 more recordings of the selected program.
  The independent sigrok decoder sees only the wires. The [local decoder](decode.py)
  also checks which end drove each line, loader results and altered traces.
* [Delayed recordings](../../../results/build7/i2c_fast_delay/result.json) cover
  the normal and stretched reads with a 403 ns target response. I used the
  [same three propagation views](../census/TIMING.md) of the final netlist.
  The simulation uses 1 ps resolution and omits cell setup and hold checks.
  The phase sweep and the three target rejections were not repeated with delays.

### What changed with propagation delays?

Each cell below measures the first rising-edge interval after the target
released SCL, in nanoseconds. Each normal read had 52 ordinary bit intervals.
They measured exactly 2,500 ns on the original and selected programs and
2,520 ns on the fixed-guard program.

| Firmware | Fast | Typical | Slow |
|---|---:|---:|---:|
| Original fast program | 2,497.050 | 2,497.040 | 2,497.090 |
| Extra clock on each low phase for data and ACK | 2,517.050 | 2,517.040 | 2,517.090 |
| Wait only if SCL is still low | 2,517.050 | 2,517.040 | 2,517.090 |

All 18 delayed reads returned the right bytes. Only the original stretched
reads fell below 2,500 ns. On the selected image, none of the 330 adjacent
rising-edge intervals was short. The minimum data setup time was 997.040 ns.

The digital checks use [NXP UM10204, revision 7.0, table 11](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=44).
They include 1,300 ns low, 600 ns high, 100 ns data setup, 600 ns START hold
and repeated START and STOP setup, and a 900 ns maximum for data and ACK
validity on unstretched bits. Ideal pull-ups omit electrical rise and fall
times. There is one transaction per capture, so no bus-free interval between
transactions was measured. This is a fixed single-controller read. Arbitration,
a stuck bus and full Fast-mode compliance remain untested.

## Replay

Run from the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout) with Python 3.11 or later. The two commands
reanalyze the saved captures. The first explicitly skips a fresh external
decode unless you add `--decode` and have the [pinned local sigrok image](../census/external/README.md#reproduce-from-the-repository-root).

~~~sh
python3 -B -m experiments.build7.i2c_fast.check
python3 -B -m experiments.build7.i2c_fast.delays
~~~

To rerun the simulations, use Icarus Verilog with interconnect support,
the sigrok image and the unmodified physical ZIP. Choose unused paths.

~~~sh
export B7_PHYSICAL=/absolute/path/to/Buscraft-physical.zip
out=$(mktemp -d)
python3 -B -m experiments.build7.i2c_fast.run --out "$out/paired"
python3 -B -m experiments.build7.i2c_fast.check --collect "$out/paired" --decode --results "$out/functional"
python3 -B -m experiments.build7.i2c_fast.delays --run "$out/timed" --results "$out/delays"
~~~
