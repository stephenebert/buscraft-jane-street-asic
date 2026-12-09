# Estimating Buscraft power from gate activity

I sampled four 12.8 µs windows on the same hosted netlist at 50 MHz. The typical
view ranged from **11.80 to 12.65 mW**. These are OpenSTA estimates for the
logic and five SRAM macros in those windows. No board or silicon was measured.

| Window | Fast, 1.32 V | Typical, 1.20 V | Slow, 1.08 V |
| --- | ---: | ---: | ---: |
| Stopped, clock running | 15.384 mW | 12.401 mW | 9.850 mW |
| SPI controller burst | 15.679 mW | 12.651 mW | 10.041 mW |
| Full-duplex UART | 15.467 mW | 12.468 mW | 9.901 mW |
| CAN after arbitration loss | 14.664 mW | 11.797 mW | 9.365 mW |

Fast uses −40 °C standard cells and −55 °C SRAM. Typical uses 25 °C and slow
uses 125 °C for both. All three use the same nominal extracted interconnect,
the hosted constraints and the same functional gate activity for each workload.
The extra decimal places help compare the table to the saved reports.

**Why is CAN below stopped?** With the UART programs loaded but stopped, the
clock still runs and the outputs are released. OpenSTA assigns 7.927 mW to the
sequential group in that state versus 7.073 mW during the four-engine CAN
sample at typical conditions. That difference outweighs the increases in
combinational and macro power. The clock group is 4.366 mW in both. OpenSTA
also groups cells without output pins, including decaps, with the clock network.
These windows exercise different data and states. Subtracting the stopped value as an idle baseline would be misleading.

## What went into the samples

- The [SPI and UART fixtures](../spi_uart/) start sampling just after the loader
  starts the transmitter. Their entire public pin records match the existing
  four-byte tests. The windows cover only the first 12.8 µs of each exchange.
- The [CAN fixture](../can_transceiver/) starts sampling 160 µs after the first
  local transmit request, after the node has yielded to a peer. The gate event
  log through the end of the sample matches the first 1,745 bytes of the
  corresponding RTL trace. This covers a short interval within the frame.
- Each VCD contains 640 rising edges. OpenSTA reports 94,697 pins annotated
  from VCD and zero unannotated in each accepted run. The clock check is 100
  million **transitions** per second at 50% duty. A constant pin can
  have a valid annotation with no transitions.
- Both typical-view controls, omitting the VCD and reading it at the wrong
  hierarchy, returned the same plausible 12.570 mW. The checker rejects both
  because all 94,697 pins lack VCD activity. The CAN scope is `can_tb/dut`.
  SPI and UART use `pins_tb/dut`.

The captures exclude uploads and use functional simulation without SDF.
They omit delay-induced glitches. Library models, short windows and the
assumed output loads limit the estimates. They give no peak, thermal,
whole-board or pad-ring power guarantee.

## Check the saved reports offline

From the repository root, with Python 3.10 or later and its standard library, run

```sh
python -B -m experiments.build7.power.check
```

The [record](../../../results/build7/power/record.json) binds the netlist,
timing inputs, source files, windows and [reports](../../../results/build7/power/).
OpenSTA's [report_power documentation](https://github.com/The-OpenROAD-Project/OpenSTA/blob/master/power/Power.tcl#L37)
specifies watts. The `1pW` in the unit header refers to the Liberty unit.
The table multiplies the global total by 1,000.

Adding the printed group values initially failed a one-part-per-million check.
The largest relative discrepancy was about 181 ppm in leakage. OpenSTA
accumulates each group and the entire design separately in single precision.
I retained all 84,194 instances per report to check that explanation directly.

The collector matches each instance name once against the netlist and checks
its reported subtotal. Each XZ file stores the three binary32 terms in
netlist order, little-endian, internal then switching then leakage.
`groups.xz` stores one classification byte per instance. The checker replays
the group and global sums separately, rounding each addition to binary32.
Every component and subtotal must agree at that precision, including both
controls. The record also gives stable sums from Python's `math.fsum`. Only
the 64 mapped antenna cells may have signed internal terms, consistent with
their opposing Liberty rise and fall entries. Their contributions are kept.

## Regenerate the evidence

Use Icarus Verilog (tested with 14.0 development build 5591c2dde), Docker with
the pinned Linux arm64 LibreLane image in [estimate.py](estimate.py) containing
OpenSTA 2.7.0, and the review release's `Buscraft-physical.zip`. The run uses
fresh directories. The large VCDs and per-instance JSON stay there.

```sh
export B7_PHYSICAL=/absolute/path/to/Buscraft-physical.zip
work=$(mktemp -d)
python -B -m experiments.build7.power.activity "$work/gates"
python -B -m experiments.build7.power.estimate "$work/gates"
python -B -m experiments.build7.power.collect "$work/gates" "$work/reports"
diff -u results/build7/power/record.json "$work/reports/record.json"
```

The offline check replays the arithmetic and checks stored trace references.
Only regeneration reads the original gate waveforms and validates the full
instance inventory. Different simulator versions can change the VCD encoding.
