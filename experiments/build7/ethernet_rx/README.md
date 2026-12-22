# Receive a 10 Mbit/s Ethernet frame

- [Recorded outcomes and limits](../../../docs/receive-retry.md#receiving-ethernet)
- [Original test plan](PLAN.md)

At 50 MHz the sampler has five clocks per bit. It follows the transitions of one digital Manchester input without a separate bit clock. The sender changes the data between frames without reloading the engines.

| Engine | Words | Work |
|---|---:|---|
| 0 | 133 | [Recover each bit](receiver.py) and indicate which writer should store it. |
| 1 | 399 | [Compute CRC-32](crc.py) after capture and expose the stored bytes and decision on the pins. |
| 2 | 266 | Store even bytes in shared SRAM. |
| 3 | 428 | Check the preamble and delimiter, store odd bytes and signal completion. |

The [testbench](receive_tb.sv) uploads programs through the loader and records the public pins. The [decoder](check.py) checks both halves of each input bit, reads the stored bytes back from the output transitions and independently computes the checksum by long division.

A fixed 64-byte frame with its eight synchronization bytes took 57.6 µs at the nominal rate. The CRC then took about 671 µs. Frame starts were about 880 µs apart. The test covers spaced digital frames. Continuous traffic, arbitrary lengths and a physical link remain untested.

## Replay the published captures

Follow the [release instructions](../../../docs/receive-retry.md#check-the-recordings) for `Buscraft-receive-retry.zip`. Its root verifier checks the Ethernet and Linux recordings without a simulator. The original survey of 1,800 isolated RTL cases is represented by summary rows and trace hashes in that archive. The full run below creates the raw traces for that survey.

## Make a new recording

Run from the repository root with Python 3.11 or later, assertions enabled, and Icarus Verilog (`iverilog` and `vvp`) on your path. The original runs used Icarus 14.0 development revision `5591c2dde`. Set `B7_PHYSICAL` to the absolute path of the [physical archive](../../../docs/current-release.md). Even RTL uses its SRAM models. The runner checks the archive and the 18 registered layout inputs.

~~~sh
export B7_PHYSICAL=/absolute/path/to/Buscraft-physical.zip
export PYTHONPATH=".:$PWD" PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d)
cp -R experiments/build7/ethernet_rx "$work/"
cd "$work/ethernet_rx"
python3 crctest/check.py
python3 run.py smoke --models rtl
python3 check.py smoke/rtl
~~~

The [CRC test](crctest/check.py) checks 18 cases at each of four memory grant phases. The six frames should yield `accept`, `bad FCS`, `bad FCS`, `header rejected`, `accept`, `accept`. A simulator completion message alone only confirms the programs stayed active.

## Repeat the full experiment

Continue in the same scratch directory. Each named output directory must be new. The delayed runs require Icarus support for `-gspecify -ginterconnect -Tmax`. Icarus skips 3,044 timing-check sections per delayed run, and the [model adaptation](../census/views.py) omits conditional SRAM checks. I count [cell delays only](../../timing-runs/) for these simulations.

~~~sh
python3 run.py first --single --models rtl gates
python3 run.py integrate --models rtl gates fast slow typ
python3 sweep.py
python3 sweep_rtl.py
python3 boundary.py
python3 ties.py
python3 stress.py
python3 audit.py
~~~

The [audit](audit.py) reassembles the programs, checks the captures, rejects four altered traces per full-receiver model and writes `verified.json`. The complete receiver produced six expected decisions at each delay corner. In the separate sampler sweep, 180 of 180 bursts decoded correctly at 5 ns bounded jitter and 56 of 60 at 6 ns. The [clock-edge controls](ties.py) move four coincident inputs by 1 ps in each direction to check simulator ordering. Neither the sweep nor those controls establish a guaranteed physical timing margin.
