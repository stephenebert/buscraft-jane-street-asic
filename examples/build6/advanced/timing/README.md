# Three buses with independent start times

This is the timing extension of the [four-engine demonstration](../README.md).
It keeps the same CAN sampler and CRC checker, LIN responder and SMBus Process
Call programs, routed pins, bus rates, payloads and rejection tests. Their
loader files must match the earlier firmware hashes. No program uses shared
SRAM in this test.

A run has six independent 11.3 ms recordings. Each starts with a reset and
a fresh upload. After arming all engines, the host sends valid, malformed
and recovery requests without touching the loader. The testbench records
every change of the host, output and output-enable bytes on the external
interface. The timestamps are picoseconds relative to the start of traffic.
It checks that all four engines remain active after each recording.

[The schedule generator](schedule.py) moves whole bus streams. For example,
the SMBus shift applies equally to SDA and SCL. The fine shifts change
phase within one 25 ns clock period. The wider shifts also change which
parts of the three transactions coincide.

## Reproduce

Run from the source root with Python 3.9+ and Icarus Verilog. Use a new
output directory. The optional timing step needs the matching prepared
Build 6 directory containing `libs.ref` and `views`. The latter contains
the [adapted gate netlist, SRAM and delay files](../../../../experiments/build6/bench/views.py).
Both steps write beneath the same destination, with separate model directories.

```sh
python3 -B -m examples.build6.advanced.timing.run --out build/three-bus
python3 -B -m examples.build6.advanced.timing.audit build/three-bus/rtl/batch0/case0/events.csv --require-drive
python3 -B -m examples.build6.advanced.timing.run --out build/three-bus --timing "$PREPARED" --jobs 3
```

The six recordings follow the schedule order, two per simulator process.
`batch0/case0` uses the original aligned schedule, `batch0/case1` uses
the first fine offset, and so on. The timing command also runs identical
unannotated gates as a control. Use the aligned drive requirement only
for the original schedule. Staggered transactions can be concurrent even
when their reply bits do not coincide.

## Reading the traces

[The independent decoder](audit.py) reconstructs the dominant-low bus
levels, checks pin ownership and samples the three protocols. It merges
only states at the same timestamp. The CAN window extends through the ACK
delimiter, LIN through the final reply stop or rejected PID, and SMBus
through STOP. Their common interval measures transaction concurrency.
Triple-low time counts only intervals when all three targets pull low.
[Negative controls](controls.py) exercise both definitions.

The timing model covers routed interconnect and cell delays at the macro
pins. It excludes external transceivers, pull-up rise times, board delay
and analog effects. Icarus skips the standard-cell timing-check sections,
and the adapter omits conditional SRAM checks. Static timing is separate.

## Results on the routed design

Private Tiny Tapeout run 47606329584 supplied the netlist and three timing
views. All 18 recordings passed, covering 54 rounds and 162 bus outcomes.
Every round contained simultaneous transactions, with 41.4875 µs as the
shortest common interval. All 54 malformed bus requests were rejected as
expected, and all 54 recovery responses were correct. The three device
outputs drove low together in 24 of 36 valid or recovery rounds. The
other 12 came from the two wide shifts that separated the reply pulses.

The recording kit includes all 18 timed captures and 12 controls. To
recheck an extracted copy from this checkout, run the following command.

```sh
python3 -B -m examples.build6.advanced.timing.verify "$EXTRACTED_KIT"
```
