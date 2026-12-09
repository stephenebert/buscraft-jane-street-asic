# October 27 complete rerun

The rerun found problems in the test and reproduction tooling. We repaired
those, retained the failed runs, and repeated the affected checks. The final
software regression passed **1,662 cases in 124 executable modules** from a
clean checkout at `21bc5d11486167a8fd0d517f19046b876862c77d`.
No production RTL changed. This is evidence for the tested behavior, not proof
that the code has no bugs.

The campaign started at `bea96129c135e8181a9b67d3ee512711e1924807`. Each
experiment records its own source identity. The association audit binds the
repaired files to their tested copies and confirms that production Verilog
still matches frozen revision `39baefd6d366a2acd9d109141b951e8599530738`.
Historical applications retain their historical circuits and source pins.

## What ran

| Area | Fresh result and scope |
| --- | --- |
| Software | 1,662 cases, no failures, errors or skips, in a new Python environment. Required observations and historical source fixtures were restored and hashed. Another 46 modules require simulator or experiment fixtures; they are outside this aggregate and have separate coverage. |
| Core and pins | Current and legacy RTL suites, 151 public-pin cases, seven host cases, ownership and watchdog proofs, five current-top boundary cases and deliberate faulty copies. The bounded decoder replay checked 524,288 constructed transitions, not all reachable states. |
| Linux applications | Nine integration cases on each engine, 30 race-window cases per engine, 20 short-pulse cases, the reusable pulse requirements, stalled-host recovery and MAX31855 acquisition/scale checks. Failed qualification attempts and unfavorable application outcomes remain recorded. |
| SPI recovery | 55 fresh RTL/routed pairs at the historical qualified test revision. All paired results and 644 frozen observation, stimulus, trace and audit files matched. Functional gates have no SDF delays. |
| Controllers | Loader and continuous-clock checks across five profile/engine combinations, JTAG with concurrent UART, timeout checks, 13 cases each under CPython and 128/256 KiB MicroPython, and the latency study. No physical board was involved. |
| Dependency rebuild | All 25 qualification phases passed after rebuilding kernel, modules and guest programs in a new workspace. Verified cached source downloads and a pinned runtime were reused. |
| Physical implementation | Fresh synthesis, placement and routing at 20 MHz in 6x4 tiles passed all 28 metric checks, nine official layout prechecks, five RTL cases and five freshly routed-netlist cases. Tools and PDK were pinned and reused. |
| Timing | Fresh static timing, input-speed and load analyses retained the expected overspeed and excessive-load failures. The supported release target remains 20 MHz. |
| Historical examples | The eight-chapter frozen demonstration, repaired-trigger comparison, destructive-read example and portable-client/OCaml experiments were rerun at their qualified revisions. These do not extend the current hardware's qualification. |

The coverage ledger accounts for 46 documented families. It distinguishes new
execution, historical replay, saved-evidence integrity checks and two checks
that need physical hardware. The 26 other guides were individually classified;
superseded exploratory guides were not all rerun. Existing hosted evidence was
checked offline. No new GitHub Actions build was launched.

Final timing uses nominal extracted RC at three cell corners. Each corner
retains 128 documented clock-load annotation exceptions and no partially
unannotated drivers. Seven existing unsupported LEF58_ENCLOSURE router
warnings are unchanged. Official layout prechecks ran on a frozen completed
streamout/LEF snapshot, then required byte identity with the final exports.
The local orchestration was adapted; the pinned official tools were unchanged.

## Problems found and fixed

| Problem | Repair and verification |
| --- | --- |
| A long checkout path was truncated by the FPGA testbench's fixed-size filename field. | Use a SystemVerilog string. The deep-path simulation and new FPGA build passed 979 checks. This wrapper belongs to the historical MCP23017 preparation setup. |
| Serial logging after reading the guest clock could consume a 19 ms test lease before the ioctl. | Remove the successful clock log from that interval. All 20 kernel checks passed with the original deadline and rejection rules. Arbitrary scheduling delays can still expire a request, as intended. |
| A complete JSON reply followed by a specific kernel scheduler message failed the race auditor's console framing. | Add a separately versioned, pre-frozen adapter for that exact suffix. It retains raw bytes and rejects malformed or unrelated text. A new 30-case run passed; the failed original was not relabelled. |
| The host transcript report omitted a supported hardware profile. | Correct the report metadata. All 29 transcript cases passed; module bytes, ABI and device-tree data were unchanged. |
| The old FPGA fixture no longer matched the repaired testbench. | Retain the 21 source-mismatch failures and publish a newly built, hash-bound fixture. The complete software suite then passed from a clean checkout. |

The dependency instructions also needed the repaired clock helper. Their
preparation commands now reconstruct the exact tested Git tree using commits
available in this repository. Both instruction blocks were executed in fresh
clones and produced the same complete tree. This source-equivalence check is
not another dependency build or a successful fresh-network download.

## Outcomes we did not change

This section records the original rerun. The later
[application repair supplement](application-repairs.md) fixes the two software
cases below in separate, paired experiments. It preserves these original results.

The driver still misses the required notification for the 1,500 microsecond
pulse; the 1,800 microsecond pulse produces the expected notification in that
digital fixture. MAX31855 raw fault data
survives acquisition, while seven original numeric display predictions still
disagree. The [scale diagnostic](../../max31855-linux.md) confirms an upstream helper can
choose the wrong scale according to directory order. That display problem
remains separate from correct raw acquisition.
The latency candidate still misses its declared benefit threshold, so the
default delay is unchanged. Overspeed, excessive load and deliberately broken
firmware remain rejected.

A small SDF capability probe demonstrated propagation delay but missed a
seeded setup violation because the simulator did not enforce the timing check.
It cannot justify claiming full SDF validation. Routed application tests are
functional without SDF delays.

Separate snapshots of local supporting checks covered 24 assembled-system
cases and 42 paired RTL/routed delay-and-phase cases. Their source manifests
remain separate from the tracked release. These use digital interconnect
assumptions, not calibrated pads, package data or board measurements.

## Read or reproduce the results

The [machine-readable summary](../../../results/revalidation_20261027_summary.json)
contains the family ledger, source identities and receipt hashes. The
additive private draft `buscraft-revalidation-2026-10-27` contains selected
reports and the matching FPGA fixture. Use the
[private engineering release list](https://github.com/stephenebert/buscraft/releases) to access it.
Older releases, failed observations and original archives are unchanged.
The receipt packet is a reduced export, not a complete runtime or raw-trace
archive for every experiment.

Use the [software regression guide](../../release-regression.md) for the full
software command and all three fixture downloads. For Linux, use the
[short-pulse dependency instructions](../../short-pulse-clean-dependencies.md) or
[recovery reproduction guide](stalled-host-clean-reproduction.md). Fresh
runtime builds and network downloads remain distinct from this campaign's
verified-cache rebuild.

No board or manufactured chip was tested. Actual RAM availability, pad and
package behavior, supply integrity and real-host scheduling still
require hardware. The new results strengthen the digital evidence within its
stated scope. They do not guarantee manufactured operation or freedom from
undiscovered bugs.
