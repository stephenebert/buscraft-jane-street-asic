# Build 6 records

Start with [the release guide](../../docs/current-release.md). The records here preserve the original run identities. The review commit is identified by the release inventory alongside the downloads. A receipt's local path or filename describes its original experiment. The portable kits retain the records needed for their individual offline checks.

| Record | Meaning |
|---|---|
| [Selected package](submission.json) | Source, layout, paper and download hashes. The release manifest adds the final review commit. |
| [Hosted layout](hosted.json), [prechecks](prechecks.json), [signoff](signoff.json) | Hosted implementation with 23 additional buffers and five SRAMs. |
| [Route comparison](comparison.json) | The local and hosted layouts differ in GDS timestamps. Their gate netlists match. The SDF date lines differ. |
| [Functional equivalence](equivalence.json), [fresh proof](proof.json), [regression](regression.json) | Logic up to SRAM boundaries, negative controls and test toolchains. |
| [Static HX711 bound](hx711-bound.json) | Three timing corners and the assumed external delay. |
| [Concurrent buses](concurrent.json) and [single faults](isolation.json) | Six relative start schedules per corner and a separate matched-control study. |
| [SPI audit](spi.json) and [UART and CRC recovery](uart-crc.json) | Complete baseline grids, revised firmware, observed failures and sampled limits. |
| [Historical campaign](history.json) and [Linux](linux.json) | Earlier firmware and application outcomes, including the original GPIO mismatch. |
| [Ordered GPIO replay](gpio-order.json) and [two-engine control](gpio-comparison.json) | The follow-up uses the same event ordering for both designs. |

The [previous design](../build5/) keeps its original records. A program first tested there may have a different result on this layout. The [coverage table](../../docs/submission-index.md) distinguishes the tests.
