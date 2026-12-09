# Improving the 40 MHz candidate's timing margin

**Current status:** this accepted candidate is selected by the normal ASIC
build. The [current hardware contract](current-hardware.md) describes adoption
and clock selection. This page preserves the original experiment and its
candidate-era scope; its statement that production was unchanged describes
the source at execution time, not today's build selection.

The candidate's RTL is unchanged. This experiment changes physical optimization
settings to improve the small margin in the [first 40 MHz build](hardware-candidate-40mhz.md).
The frozen engineering baseline and supported 20 MHz release remain intact.

The complete physical flow, all 28 base metric checks, independent evidence
audit and routed functional replay passed. All nine official Tiny Tapeout
layout checks also passed, with no failures, errors or skips.

## Keep the constraints, repair the path

The original worst path was from `rst_n` to host readback output `uo_out[4]`.
It passed timing by only 0.039 ns. Its large reset and active-signal buffer tree
was a better first target than changing reset behavior or exempting the path.

The two experiments raise the placement and post-global-route setup optimization
margins. These are requests to the optimizer, not the acceptance test. Both
trials must earn at least **0.5 ns final setup slack at every cell corner**.

| Implementation | Placement / routing optimizer targets | Worst final setup slack | 0.5 ns target |
| --- | --- | ---: | --- |
| Original 40 MHz build | 0.05 / 0.025 ns | +0.039183 ns | Below target |
| First tuning trial | 1 / 1 ns | +0.181862 ns | Rejected |
| Second tuning trial | 2 / 2 ns | +1.499005 ns | Met in extracted STA |

The first trial's physical flow and 28 base metric checks passed, but its
independent audit failed the stronger setup-margin requirement. Its reports
and original checker sources are retained. Official layout prechecks were not
run for that rejected trial. Estimated post-route-optimization slack was more
optimistic than the final extracted result, which motivated the second trial.

The second trial upsizes cells in the reset and active-signal buffer tree.
The same worst path now arrives at 13.250995 ns against a 14.750000 ns required
time. No RTL reset changes or timing exceptions were added.

| Cell corner | Second trial's worst setup slack |
| --- | ---: |
| Fast, 1.32 V, -40 C | +3.399738 ns |
| Typical, 1.20 V, 25 C | +2.695072 ns |
| Slow, 1.08 V, 125 C | +1.499005 ns |

All three report zero setup and hold violations. Worst hold slack is
+0.148479 ns. The 25 ns project period, absolute 10 ns input and output budgets,
6 fF output load, 0.25 ns uncertainty, 5% derating and 6x4 footprint are unchanged.
The three cell-library corners use nominal extracted interconnect RC. Their
temperatures describe timing models, not measured chip temperatures.

Reported standard-cell area is 592,304 square micrometres, compared with
592,273 in the first 40 MHz candidate. Utilization changes from 65.6318% to
65.6352%, with 36,513 non-filler standard cells instead of 36,510. These are
standard-cell metrics; total instance counts also include filler cells.

The audit binds final layout, netlist and parasitic exports to the implementation
used for timing. No connected drivers are missing parasitic annotation and no
unconstrained paths remain. All 130 raw unannotated clock-load outputs are
verified disconnected. Intermediate warnings remain in the retained reports.

## Functional checks and controller migration

The new routed netlist passed 45 sum/CRC application cases with 1,278 payload
bytes and 582 independently decoded UART frames. Its response CSV and complete
746,916-cycle UART trace match the earlier 40 MHz RTL and mapped-cell packets
byte for byte. The same run also passed 7,428 core unit cases on RTL at the
core fixture's fixed 50 ns period. Only the application fixture uses the
selected 25 ns period in these retained runs. The core unit cases are separate
from the routed application replay.
The final exported netlist is byte-identical to the completed routing-stage
netlist and compiled snapshot used by that replay.

A separate [hosted check](hosted-candidate-check.md) passed 123 software tests
and the core and application cases using observed 25 ns periods. It uses a
derived core fixture and retains the original 50 ns fixture unchanged. Its
response and UART trace hashes match the local application results.

The [controller and Linux migration](clock-profile-40mhz-results.md) is a
separate functional study. It adds an explicit 40 MHz profile while preserving
the 20 MHz default. A 24 ms controller deadline stays below the existing
watchdog's shortened 26.208 ms interval. Its peer UART uses 256 cycles per bit
to preserve 156,250 baud. The CRC benchmark above instead uses 128 cycles per
bit at 40 MHz, intentionally testing 312,500 baud. These are different workloads.

## Limits

The [40 MHz build record](../results/buscraft40_build_binding.json) identifies
`hardware_margin_20261029.json` by hash. That file, its companion
`hardware_margin_20261029_manifest.json` and the raw archive are outside this
checkout. The archive contains
the final physical exports, timing reports, official layout checks, routed
replay and the rejected first tuning trial with its original checker sources.
A fresh clone alone does not include this archive or the cached CAD dependencies.

The layout check's reporting process was interrupted while its container kept
running. A separate collector recovered the result from the captured container
exit status, all nine raw XML cases and unchanged tool, input and layout hashes.
The package retains that proof and the original incomplete report and log.
An earlier invocation that stopped before producing final XML is retained
separately as incomplete; it is not counted as a pass.

This remains an experimental block implementation. It does not replace the
current release or establish board, pad, package or silicon behavior. Gate
replay uses functional cells without SDF.

The timing result does not imply that USB or Linux handling becomes twice as
fast. The SDK may select a slower controller CPU for this clock, and the Linux
fixture pauses chip time during guest/IPC waits. Real-time fixture behavior
still needs physical validation. Production assembler support and the dedicated
MAX31855 Linux fixture are outside this timing result; the later
[assembler and application migration](archive/notes/byte-operations-and-40mhz-applications.md)
records their separate checks.
