# A write changes a later MDIO read

One 75-word program on engine 0 held a 16-bit scratch register in W. The
station drove MDC on UIO0 at 1 MHz and shared MDIO on UIO1 with the target.
Firmware checked the start, opcode, PHY address, register number and write
turnaround. It received each word MSB first and shifted the saved value
back on reads. The beacon supplied data to the station only. The firmware
contains no reply table.

| PHY 1 write to register 16 | Next transaction | PHY 1 readback |
|---|---|---|
| EDC6 | PHY 2 read, target stayed high impedance | EDC6 on the very next frame |
| C6ED | PHY 1 read | C6ED |
| 0000 | PHY 1 read | 0000 |
| FFFF | PHY 1 read | FFFF |

The first attempt passed the [registered trial](../PLAN.md) on RTL and
the final functional gates. All 1,199 pin records matched byte for byte.
Each model ran nine frames after one upload and start, with 32 preamble
ones per frame and one idle clock between frames. All four addressed reads
gave a released first turnaround bit and a driven zero on the second.
The independent decoder rejected a changed data sample that turned the
first reply into 6DC6. No firmware or test fixes were needed.

## Timing and scope

All 26 observed changes in target drive or data came 70 ns after an MDC
rising edge, leaving 930 ns before the station sampled the next bit.
These figures cover one clock phase in a functional simulation without
propagation delays. The [TI DP83848x data sheet, revision E](https://www.ti.com/lit/ds/symlink/dp83848m.pdf)
describes the frame format in section 6.4.3.2, Table 6-4 and Figures 6-2
and 6-3. Its AC timing requirement T2.3.1 specifies a maximum 30 ns
MDC-to-MDIO output delay for that device. **The observed 70 ns exceeds
that device-specific limit.** The registered check concerns Clause 22
framing, live data and turnaround at 1 MHz. Register 16 is a synthetic
scratch location. The trial excludes PHY link behavior, preamble
suppression, electrical compliance and physical timing.
