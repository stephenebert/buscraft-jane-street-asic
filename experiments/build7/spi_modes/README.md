# One SPI controller, four clock modes

One 50 MHz engine drove chip select, clock and outgoing data while
it read four bytes from a simulated target. Changing the firmware selected
the idle clock level and which edge sampled the reply. Changing only the
target changed all 32 received bits. The program stored the bytes in shared
SRAM and returned them over the public loader after the burst.

The new modes are 1, 2 and 3. Mode 0 repeats the earlier controller program.
The [plan](PLAN.md) specifies the test and records a follow-up on simultaneous
events. The base checkout is `0dbc637600032eef811f5cc0db51e47efd04eea0`.
All 18 qualification inputs were unchanged. The hosted netlist SHA-256 is
`40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a`.

| Mode | Idle clock | Sampling edge | Words of 512 | RTL and gate pairs | Normal bursts with delays |
|---|---|---|---:|---:|---:|
| 0 | Low | First, rising | 59 | 6/6 | 3/3 |
| 1 | Low | Second, falling | 60 | 6/6 | 3/3 |
| 2 | High | First, falling | 59 | 6/6 | 3/3 |
| 3 | High | Second, rising | 60 | 6/6 | 3/3 |

## What the receiver saw

Each image sent `03 AC 70 4D` most significant bit first under one active-low
select. UIO0 through UIO3 carry MOSI, MISO, SCK and select respectively. The
[fixture](pins_tb.sv) verified each loaded word and checked for contention,
unexpected host commands, incorrect readback, failure to halt and failure
to release pins. The [decoder](decode.py) uses only the public pin changes
and the selected mode. A separate sigrok SPI decoder read both directions
on each of the 24 functional gate recordings.

| Target behavior, repeated in each mode | Bytes returned by the loader | Interpretation |
|---|---|---|
| Launch 20 ns after the reference edge | `5C E2 81 36` | Normal exchange |
| Complement the reply | `A3 1D 7E C9` | Same controller image accepted new input |
| Invert MISO 60 to 180 ns after the first sample | `5C E2 81 36` | Sampling 140 ns late would have given `DC E2 81 36` |
| Supply every bit 40 ns after its sample | `AE 71 40 9B` | Deliberate corruption. The first sample read the pull-up and later samples read the preceding bit. No error flag was raised. |
| Launch at 19 ns and 21 ns, two trials | `5C E2 81 36` | Both controls reproduced the normal reply |

The late-data case passed the test because it exposed the predicted failure.
The program has no checksum or application-level check. A successful halt
alone does not establish that the reply was correct.

For modes 0 and 2 the first launch reference is select assertion. For modes 1
and 3 it is the first clock edge. The firmware accounts for the two-cycle
input synchronizer. Only the normal case was run with propagation delays.

## Timing and recording checks

All 12 delayed bursts returned the normal bytes. The 28 intervals within
bytes in each burst were all 400 ns (2.5 MHz). Across byte boundaries, the
sample intervals were 480, 480 and 480 ns in modes 0 and 2, and 520, 480 and
480 ns in modes 1 and 3. Functional select durations were 13.24 and 13.30 µs
respectively. These are finite bursts with gaps. The experiment establishes
neither a maximum rate nor continuous streaming.

| Propagation view | SCK edge offset from the core clock | Shortest stable MISO interval before a sample |
|---|---:|---:|
| Fast, 1.32 V, −40 °C | 2.130–2.280 ns | 158.970 ns |
| Typical, 1.20 V, 25 °C | 3.260–3.490 ns | 158.330 ns |
| Slow, 1.08 V, 125 °C | 5.260–5.640 ns | 157.320 ns |

The intervals describe the digital fixture. Icarus applied the registered
propagation views with 62,854 interconnect and 87,969 cell paths each.
I count [cell delays only](../../timing-runs/) for this replay.
The adapter omitted five macro timing-check sections and Icarus skipped
3,044 unsupported timing-check sections per view. This is simulation with
an ideal peer. Electrical compliance, physical setup and hold margins,
board behavior and a device-specific command set remain untested.

All 24 RTL and functional gate pairs had the same per-wire events at the
same timestamps. Only 18 pairs produced identical CSV files. In modes 1 and
3 the normal, complemented and pulse trials recorded seven simultaneous
MOSI and MISO changes as separate rows in RTL and combined rows on gates.
The checker examines each raw trace before comparing per-wire transitions.
All eight 19 and 21 ns controls matched byte for byte. The original mode 0
program and its three previous captures also matched. See the
[functional results](../../../results/build7/spi_modes/result.json) and
[delay results](../../../results/build7/spi_modes_delay/result.json).
Each adjacent `captures.zip` contains the original pin records and loader reports.

## Replay

Run from the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout) or the extracted quick kit with Python 3.11 or newer. The
offline checks reassemble the images, decode the pin records, check readbacks
and test seven deliberately altered versions of each trace. The first check
compares saved sigrok annotations and prints a skip for fresh external decoding.

~~~sh
python3 -B -m experiments.build7.spi_modes.check
python3 -B -m experiments.build7.spi_modes.delays
~~~

For a fresh sigrok decode, use the pinned Docker image from the included
[recipe](../../independent_i2c_decoder/Dockerfile). With the image already
installed the command runs offline.

~~~sh
python3 -B -m experiments.build7.spi_modes.check --decode
~~~

For fresh simulations set `B7_PHYSICAL` to your local copy of
`Buscraft-physical.zip`. Use Icarus with interconnect support (tested with
14.0 development), the sigrok image above and fresh output directories.

~~~sh
out=$(mktemp -d)
python3 -B -m experiments.build7.spi_modes.run --out "$out/pairs"
python3 -B -m experiments.build7.spi_modes.check --collect "$out/pairs" --decode --results "$out/functional"
python3 -B -m experiments.build7.spi_modes.delays --run "$out/timed" --results "$out/delays" --jobs 3
~~~
