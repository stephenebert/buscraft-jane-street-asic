# UART and SPI timing

> **Earlier design, Build 5 at 40 MHz.** See [serial timing](../../serial-timing.md) for the 50 MHz simulation results.

Complete local three-corner rerun bound to the byte-identical hosted netlist and models. Each of the three routed and three simulator-adapted SDFs differs only in its DATE header.

## UART

| UART nominal rate | Matched RX, frozen → Build 5 | ±2% peer RX, frozen → Build 5 | Build 5 TX matched / ±2% |
|---:|---:|---:|---|
| 5.000 Mbaud | 189 → 189 of 189 | 672 → 672 of 672 | pass / pass |
| 6.667 Mbaud | 189 → 189 of 189 | 672 → 672 of 672 | pass / pass |
| 10.000 Mbaud | 189 → 189 of 189 | 672 → 672 of 672 | pass / pass |
| 13.333 Mbaud | 189 → 189 of 189 | 672 → 672 of 672 | pass / pass |
| 20.000 Mbaud | 189 → 189 of 189 | 579 → 579 of 672 | pass / pass |
| 40.000 Mbaud | 189 → 189 of 189 | 582 → 585 of 672 | pass / pass |

The matched suite observed 1,323 receive frames, including the 50 Mbaud peer test. The independently clocked suite observed another 4,032. Each rate includes deliberate bad stops. TX sends six fixed bytes and the independent receiver decodes them at 40%, 50% and 60% of each bit. RX accepts one frame per arm and reports through the public loader. The rates are measured at the macro pins.

With a 50 Mbaud peer and the 40 Mbaud image, Build 5 passed 24/162 valid receives, rejected 0/27 bad stops, and produced the correct transmit decode at 0/3 corners. The frozen values were 24/162, 0/27 and 0/3 respectively.

- All RX witnesses and TX decodes
- Offset-clock results
- Comparison by phase

## SPI

| SPI role | Frozen clean | Build 5 clean | First higher Build 5 failure |
|---|---:|---:|---|
| Prepared AA playback | 5 MHz | 5 MHz | 5.26316 MHz (0/12 passed) |
| Live byte plus one | 4.3478 MHz | 4.3478 MHz | 4.54545 MHz (42/48 passed) |
| One-byte CRC-8/SMBus | 1.4286 MHz | 1.4286 MHz | 1.44928 MHz (45/48 passed) |

All 2,808 original rate, phase, request and corner combinations were replayed. 0 changed from failing to passing, and 0 changed from passing to failing. The final measurement grid contains 2,808 transactions. A clean rate requires every specified point and every slower measured rate to pass. The complete matrix includes isolated higher clean points where present. Bus setup uses 10 ns of propagation delay each way and independent sampling checks of 5 ns for playback and increment, or 50 ns for CRC-8.

- Per-rate and per-corner results
- Failed samples
- Changed case outcomes

Each timing run uses cell, interconnect and SRAM propagation with the maximum SDF delay field. Icarus reports 1,531 skipped standard-cell timing-check sections per annotated simulation. The SRAM adapter exposes the sixteen output arcs separately and omits unsupported conditional timing checks in both SRAMs. The traces come from a digital model. They establish sampled limits on these finite workloads, clock phases and peer frequencies.

- Exact sources and simulator commands
- SD-tested SDF and SRAM adapters

The original release was `buscraft-review-build5-sram512`. See the [Build 5 workload results](build5-compatibility.md) and [50 MHz timing](../../serial-timing.md).
