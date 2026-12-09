# Earlier experiments by topic

Start with the [50 MHz results](../results.md) for observations on the submitted chip. The 8×4 tile size stayed the same across several designs. The clock, engine count and firmware changed. The [design history](README.md) identifies each version.

| Question | Earlier study | Where to check the final design |
|---|---|---|
| How did the instruction checks change? | [20 MHz transition test](notes/core-transition-replay.md) and [6×4 instruction checks](notes/current-core-verification.md) | [Four-engine reference model](../../test/build7_reference/README.md) |
| Could the second engine keep running during a stall? | [Linux I²C recovery with UART](notes/stalled-host-linux-review.md) | [Workloads repeated at 50 MHz](../results.md) |
| What happened when the sensor returned bad data? | [November MAX31855 acquisition](../final-8x4-acquisition.md) | [Acquisition boots and delay sweep](../results.md) |
| Why did Modbus use two engines? | [128-word limit and two-engine follow-up](../modbus-diagnostic.md) | [One-engine implementation](../../examples/build7/README.md) |
| How fast did serial replies work? | [6×4 SPI recovery](notes/checksum-routed-replay.md) and [Build 5 timing](notes/build5-serial-timing.md) | [UART and SPI timing](../serial-timing.md) |
| Which firmware was tried on the larger instruction store? | [Build 5 carryover](notes/build5-compatibility.md) and [short firmware profiles](../build5-firmware-profiles.md) | [Results by origin](../results.md) |
| Which layout was checked? | [November 6×4 build](notes/hosted-review-20261104.md) and [proposed bench](notes/current-board-review.md) | [Selected layout and timing evidence](../current-release.md#physical-implementation) |

In older notes, “current” and “final” refer to the design under test at the time. Use the [50 MHz instructions](../build-and-bringup.md) to run examples from this checkout. Board plans describe proposed tests. All reported protocol measurements here come from simulation.
