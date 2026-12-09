# One faulty bus with two healthy peers

In all nine single-fault simulations on the routed design, only the targeted request failed. Both healthy buses produced **exactly the same pin transitions at exactly the same simulated times** as the matching all-good recording. Each affected bus then answered a different valid request without a reset or reload.

At each of three corners, we replayed four 11.3 ms recordings on the same 40 MHz Build 6 layout. Each recording began with a valid exchange on all three buses. In the middle round, just one request changed in each fault case. A fourth recording kept all requests valid as the control. All three buses then received new valid requests. The four recordings at each corner had identical timing schedules. The first round used the original alignment, the middle used sub-cycle offsets, and the last staggered the starts more widely. The [plan](PLAN.md) specifies every offset and expected response.

| Middle round | CAN | LIN | SMBus | Minimum three-way overlap |
|---|---|---|---|---:|
| Clean control | ACK | 3C A7 89 | 01 3F | 376 µs |
| Flipped CAN CRC bit | No ACK | 3C A7 89 | 01 3F | 376 µs |
| Invalid LIN parity | ACK | Silent | 01 3F | 284.831250 µs |
| Unsupported SMBus command | ACK | 3C A7 89 | NACK | 81.515625 µs |

Values are hexadecimal. The recovery round used CAN ID 73F with data FF, LIN PID 61 returning C0 5D 80, and SMBus command 7E returning 14 4D. The overlap measures time with three transactions in flight. The three targets may drive their replies at different times.

## What the checker compared

The 12 delay-annotated runs included nine fault cases and three matched clean controls. All 36 rounds overlapped. The checker decoded 108 bus outcomes, including nine expected rejections and nine recoveries on the previously affected bus. It compared 18 complete healthy-peer waveforms with their controls, including 2,160 signal transitions during the challenge rounds. Each comparison covers the bus output enable and, for CAN, the four public loopback signals. The controller signals are checked independently against the original host requests. Timestamps are in picoseconds. Only transitions at exactly the same time are merged.

Four RTL and four unannotated gate runs passed separately. The checker rejected 102 altered timed recordings and 68 altered controls. These include 1 ps shifts that preserve the decoded reply but break the comparison with the clean waveform. The fresh RTL reproduction also matched all four original RTL recordings byte for byte.

## Scope

The two CAN engines sampled a standard one-byte frame at 125 kbit/s and checked CRC-15 before acknowledging. A third engine handled LIN headers at 19,200 bit/s, and a fourth handled SMBus Process Call at 100 kHz without PEC. The firmware matches the earlier four image hashes. No shared data SRAM was used. This tests the named faults at the scheduled offsets. It does not establish fault isolation for arbitrary firmware, other errors or competing SRAM accesses.

The [model record](identity.json) identifies hosted run 47606329584 and the routed netlist. Icarus used the maximum delay tuple for fast, typical and slow models. Each view preserved 61,048 interconnect arcs and 84,765 propagation paths. Icarus skipped 3,072 standard-cell timing-check sections per annotation, and the adapter omitted five conditional SRAM timing-check sections per view. Static timing is separate. The digital simulations exclude board effects, analog pull-ups and external transceivers. There are no physical measurements.

The [quick review kit](../../../docs/current-release.md) contains the simulation fixture, inputs, captures, verifier and rerun instructions under `isolation/`. See also [the decoded results](../../../results/build6/isolation.json).
