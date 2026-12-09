# Build 5 workload carryover

Each row uses the same registered Build 5 design and functional models of the routed gates. Linux ran in QEMU. The clock and pin timestamps are simulated. The separate SDF timing studies identify the layout and timing corner for their results. Tiny Tapeout run 47580951758 produced the same logical netlist. Its four foundry simulation models and the registered RTL also match byte for byte. Design identity

| Workload | Coverage | Observed result |
|---|---|---|
| JTAG at 20 MHz | 9 original launches covering IDCODE, BYPASS and three deliberate negative controls. | Pass. 9 launches, 18 observed files. Every file matched the earlier gates byte for byte. |
| JTAG at 40 MHz | 68 launches covering both engines, all starting TAP states and reference UART runs. | Pass. 68 launches, 204 observed files. Every file matched the earlier gates byte for byte. |
| SPI recovery at 20 MHz | 55 original launches covered the 3,072 ordinary recovery cases and their controls. | Pass. 55 launches, 110 observed files. Every file matched the earlier gates byte for byte. |
| SPI recovery at 40 MHz | 9 original launches covered the 1,536 ordinary recovery cases and their controls. | Pass. 9 launches, 27 observed files. Every file matched the earlier gates byte for byte. |
| SPI checksum replies | 28 original launch configurations covered 438 expected replies. | Pass. 28 launches, 140 observed files. Every file matched the earlier gates byte for byte. |
| Changing replies | 89 configurations produced 113 captures, including 24 restarts and five faulty-program controls. | Pass. 89 launches, 339 observed files. Every file matched the earlier gates byte for byte. |
| MAX31855 acquisition at 40 MHz | Five fresh QEMU boots, including omitted-rearm and frozen-frame controls. | Pass. 5 fresh boots. Each captured pin transition, frame, clock edge and program image matched, with 3 additional observer controls. |
| Earlier MAX31855 workloads at 20 and 40 MHz | Thirty original Linux command streams and two watchdogs, replayed into Build 5 gates. | Pass. 30 archived guest transcripts and 2 watchdogs. 224 output files were checked against the prior gates. |
| MAX31855 with declared fixture delays | 42 digital-link conditions, run with fresh Linux on both Build 5 RTL and gates. | Pass. 84 boots and 4 controls, 672 frames and 21,504 sampled bits. 42/42 RTL/gate waveforms were byte-identical. The historical application display prediction differed in 78 boots. |
| Pre-armed trigger firmware | 28 original busy and isolated runs across fourteen input histories. | Pass. 28 launches, 56 observed files. Every file matched the earlier gates byte for byte. |
| Pre-armed GPIO before Linux initialization | Two fresh QEMU boots begin with the trigger already armed. | Pass. 2 new boots, 2,000 queries. Linux saw 0 events in the no-event control and 1 in the pulse case. |
| Stalled I²C with UART at 40 MHz | Five fresh QEMU boots covered the healthy transfer, three stall positions and a stale-payload control. | Pass. 5 fresh boots. The original checker independently audited guest pauses, application outcomes and concurrent UART behavior. |
| Stalled I²C with UART at 20 MHz | Five fresh QEMU boots used the original 6×4 fixture, plus five isolated UART captures. | Pass. 5 fresh boots. 10 records matched the original 6×4 captures byte for byte. |
| MCP23017 pin schedules | 39 original schedules with independent comparisons at half clocks and between-clock forcing points. | Pass. 39 schedules, 11,642,562 half clocks and 941 between-clock checks. Every recorded change matched. |
| MCP23017 Linux driver | 28 fresh QEMU cases covering historical workloads whose final read completed. | Pass. 28 new Linux runs. 23 matched the original strict comparison. Each changed guest schedule has a separate application audit and a same-input RTL replay. |
| GPIO request schedules | 53 retained Linux request schedules replayed against the gates, each with an isolated UART reference. | Pass. 53 archived schedules replayed. 106/106 busy and isolated pin records matched byte for byte, including the half-phase 40 MHz input. |
| GPIO Linux driver | 53 archived case definitions. The fresh QEMU guests use the archived kernel, guest image and effective virtual-clock settings. | Pass. 53 of 53 historical application outcomes qualified. 53 fresh guest cases finished on the archived clock settings. 45 busy and 53 isolated records matched every original field. The historical behavior includes 2 missing-edge outcomes. Build 5 RTL independently reproduced both files for all 8 changed guest schedules. |
| Programmable triggers | Eight recipes on both engines received 120 chronological histories each. | Pass. 1,920 original application verdicts reproduced. 1,920 histories matched the pin-value sequence and 1,760 also matched the earlier routed-gate timestamps. All 1,920 matched the original RTL timestamps. In 160 engine 0 histories a single transition was one 50 ns clock later than on the earlier gates, with the input on the sampling edge. For one history, shifting that input 2 ps either way gave identical gate captures. |

## GPIO guest attempts

The archived launch records used a separate QEMU instruction-count wrapper for 7 cases. Their initial launches used the planned clock arguments. The corrected launches used the effective arguments from the original wrapper. 8 initial guest launches ended before qualification. Successful retries count once per historical case.

| Case | First launch | Corrected launch and retries, in order | Final outcome |
|---|---|---|---|
| abi/capture_fix-v2-falling-persistent | LI_ERROR IRQ observation never settled: Connection timed out (851 requests) | retry-1: LI_ERROR IRQ observation never settled: Connection timed out (521 requests) / retry-2: LI_ERROR IRQ observation never settled: Connection timed out (808 requests) / tmpfs-01: completed (1019 requests) | Historical guest outcome reproduced |
| abi/capture_fix-v2-falling-pulse | LI_ERROR IRQ observation never settled: Connection timed out (626 requests) | retry-2: LI_ERROR IRQ observation never settled: Connection timed out (755 requests) / retry-3: completed (1019 requests) | Historical guest outcome reproduced |
| abi/edge_snapshot-v2-both-no-event | Completed, planned clock arguments | effective-clock: completed (1016 requests) | Historical guest outcome reproduced |
| abi/edge_snapshot-v2-falling-persistent | Completed, planned clock arguments | effective-clock: LI_ERROR IRQ observation never settled: Connection timed out (796 requests) / retry-5: completed (1019 requests) | Historical guest outcome reproduced |
| abi/edge_snapshot-v2-falling-pulse | Completed, planned clock arguments | effective-clock: completed (1019 requests) | Historical guest outcome reproduced |
| abi/edge_snapshot-v2-rising-pulse | Completed, planned clock arguments | effective-clock: completed (1019 requests) | Historical guest outcome reproduced |
| clock/edge_snapshot-20mhz-phase0-v2-rising-pulse | LI_ERROR IRQ observation never settled: Connection timed out (906 requests) | retry-1: LI_ERROR IRQ observation never settled: Connection timed out (518 requests) / retry-3: completed (1019 requests) | Historical guest outcome reproduced |
| clock/edge_snapshot-40mhz-phase0-v2-both-no-event | LI_ERROR IRQ observation never settled: Connection timed out (696 requests) | retry-4: completed (1016 requests) | Historical guest outcome reproduced |
| clock/edge_snapshot-40mhz-phase0-v2-low-both-1500us | LI_ERROR IRQ observation never settled: Connection timed out (983 requests) | retry-4: completed (1019 requests) | Historical guest outcome reproduced |
| pulse/complete_fix-delay_0010us_pulse_2000us | LI_ERROR IRQ observation never settled: Connection timed out (646 requests) | retry-5: completed (1021 requests) | Historical guest outcome reproduced |
| pulse/complete_fix-delay_1300us_none | LI_ERROR IRQ observation never settled: Connection timed out (557 requests) | retry-6: completed (1015 requests) | Historical guest outcome reproduced |
| pulse/complete_fix-delay_1300us_persistent | LI_ERROR IRQ observation never settled: Connection timed out (803 requests) | retry-6: completed (1018 requests) | Historical guest outcome reproduced |
| pulse/old-delay_1300us_none | Completed, planned clock arguments | effective-clock: LI_ERROR IRQ observation never settled: Connection timed out (726 requests) / retry-7: completed (1017 requests) | Historical guest outcome reproduced |
| pulse/old-delay_1300us_persistent | Completed, planned clock arguments | effective-clock: completed (1020 requests) | Historical guest outcome reproduced |
| pulse/old-delay_1300us_pulse_0050us | Completed, planned clock arguments | effective-clock: LI_ERROR IRQ observation never settled: Connection timed out (832 requests) / retry-7: completed (1020 requests) | Historical guest outcome reproduced |

0 unresolved application cases. Console output, per-attempt commands and captured pins are in the evidence ZIP. A guest IRQ-settle timeout records the observation guard expiring before the fixture completed. Its physical cause is undetermined.

The MCP23017 pin campaign contains all 39 historical input schedules. Eleven of those historical guest runs ended with a stalled driver operation. The fresh-guest campaign covers the other 28.

[Download and verify the complete carryover evidence](../../current-release.md).
