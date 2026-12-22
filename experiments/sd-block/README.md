# Can I write a whole SD block and get it back?

I wrote 512 bytes to sector 7, tried to read sector 6 and tried to write
sector 263. Both bad addresses got an error. I read sector 7 and got every
byte back, followed by the right CRC, `4BE6`. The host ran at 400 kHz.
The chip ran at 50 MHz with the same RTL as the submission.

## Where does the next byte go?

The memory instructions have a literal address. I couldn't increment a
pointer. Instead I moved the sector past address zero, one 16-bit word
at a time.

* Engine 0 (408 words) reads or writes a word over SPI. On a read it
  saves the old head of the sector to put back at the end. On a write
  it puts the new pair of bytes there instead.
* Engines 1 and 2 (263 words each) shift 128 words apiece. Before they
  start, engine 0 saves the word crossing the boundary between them.
  One complete read turns the sector all the way around.
* Engine 3 (47 words) watches the bits leaving on MISO. The built-in CRC
  uses the Modbus polynomial. For the SD CRC, I doubled a 16-bit register
  and used a spare pad to read back the bit that fell off the top. That
  bit and MISO tell me when to XOR in `1021`.

The [programs](firmware.py) use the [ordinary loader](block.sv).
UIO0–3 carry MOSI, MISO, SCK and active-low CS in that order. UIO4 is
the feedback pad. The host writes no program or memory during a transfer.

## Could I predict the first bad bit?

For a fresh sector I changed one bit in a **copy** of engine 3's program.
Instruction 24 changed from `4421` to `4420`. That changes the low byte
of the polynomial from `21` to `20`. All four engines still run.

Before launching either simulation, [challenge.py](challenge.py) ran
the [Python interpreter](../../test/build7_reference/model.py) on both
sets of raw program words and saved [two predictions](forecast.json).
The sector would come back unchanged. The CRC would be `F834` in the
first run and `94A0` in the second. The first CRC bit would be high in
both runs. For the second bit the changed program would pull MISO low
21,410,119,999 ps after capture began.

That was the first difference in the [RTL recordings](challenge.zip).
The host sampled it at 21,411,250,000 ps. All 8,544 selected samples
in each run agreed with the prediction, as did all 2,097 and 2,101
changes of the MISO and output-enable pair. The ordinary SD decoder
rejected the altered CRC. For each program the [functional gate recording](comparison.json)
matched RTL byte for byte. The archive keeps one copy of each distinct
recording. The comparison file gives both hashes.

![The two simulated reads return the same data. The CRC begins 1111 in the original and 1001 in the altered program.](crc.png)

The [predictor](prediction.py) reconstructs the loader schedule, memory
slots, two input stages and wire delays from the fixture. It sees the
host bytes and raw instructions, with no observations of the DUT. I
developed it with the earlier recordings available and ran the new pair
locally. This was a separate exercise from the registered random draws.

## What the host tested

The [SPI block format](https://elm-chan.org/docs/mmc/mmc_e.html) uses
single-block write (CMD24) and read (CMD17) here. I started with one
zeroed, volatile block in the ready state. The host always clocks to
the end of the command. It sends a start token `FE` and two dummy CRC
bytes on writes. The reply is `05`, two busy bytes and `FF`. A read
returns a start token, 512 bytes and a computed CRC-16. The two bad
addresses return `20`. Addresses and command numbers are decimal.

The longer RTL run read zeros, wrote the first sector, tried the two
wrong addresses, read the data twice, overwrote it with two copies of
`00` through `FF`, then read it again. The four CRCs were `0000`,
`4BE6`, `4BE6` and `40DA`. There was no reset or reload. Three further
RTL runs varied both the payload and launch phase. Their read CRCs
were `1047`, `F02C` and `7186`. The standard RTL and functional gate
recordings matched byte for byte.

I repeated the first four transactions with routed delays. These are the
shortest intervals from the last MISO or enable change to a host sample
and from that sample to the next change, measured separately over the
response bits.

| View | Bytes read | CRC | Shortest setup | Shortest hold |
|---|---:|---|---:|---:|
| Fast | 512 | `4BE6` | 728.131 ns | 1,351.849 ns |
| Typical | 512 | `4BE6` | 727.171 ns | 1,352.809 ns |
| Slow | 512 | `4BE6` | 725.391 ns | 1,354.539 ns |

The [decoder](decode.py) reconstructs every host edge and checks each
response, output-enable window and data transition. It uses Python's
`crc_hqx` with initial value zero. In memory I changed a data bit, changed
a CRC bit and inserted a 100 ns pulse between samples. The checker
caught all three. Only looking at the rising edges would miss the pulse.

This program assumes complete frames, SPI mode 0 and CRC checking off
on incoming commands and writes. It omits initialization, multiblock
commands and persistent storage. Early deselection can leave MISO driven
and the sector partly shifted. Reset and reload after an abort. The host
uses a fixed clock schedule and checks the reply afterwards.

## Reproduce

From the repository root with Python 3.11 or later, check the
[recordings](captures.zip) against the [results](results.json), then
recompute the two predictions and compare the recordings.

~~~sh
python3 -B experiments/sd-block/verify.py
python3 -B experiments/sd-block/challenge.py
~~~

To redraw the [plot](plot.py) from those recordings, run
`python3 -B experiments/sd-block/plot.py /path/to/plot.png` with Matplotlib installed.

With Icarus Verilog 14, choose new output directories for simulation.
The last command below predicts both outcomes for data of your choice
before starting either simulation. Omitting `--seed` repeats the saved pair.

~~~sh
python3 -B experiments/sd-block/run.py --out build/sd --jobs 2
python3 -B experiments/sd-block/prediction.py --folder build/sd/standard
python3 -B experiments/sd-block/challenge.py --out build/guess --seed another-sector
~~~

For gates, use the [physical kit](../../docs/current-release.md#get-the-review-package).
The timing runs take much longer than the RTL runs.

~~~sh
kit=/path/to/Buscraft-physical.zip
python3 -B experiments/sd-block/run.py --out build/sd-gates --model gates --physical "$kit"
python3 -B experiments/sd-block/run.py --out build/sd-delay --model timed --jobs 3 --physical "$kit"
python3 -B experiments/sd-block/challenge.py --out build/guess-gates --physical "$kit"
~~~

The fixture uses 10 ns each way. I count the [earlier 1 ps runs](../timing-runs/)
as cell delays only. I selected maximum tuples from the [three routed views](../../results/build7/census/delay-inputs.json).
The adapter omits five SRAM timing-check sections and Icarus skips
another 3,044 per run. The setup and hold figures describe the nearest
MISO or enable change around each host sample during the reply.
They measure neither the input synchronizers nor a board.
