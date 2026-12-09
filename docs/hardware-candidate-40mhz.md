# Byte-operation candidate at 40 MHz

This page records the first physical run, on 28 October 2026. The later
[timing-margin study](hardware-margin-40mhz.md) and
[controller/Linux results](clock-profile-40mhz-results.md) are separate
follow-ups; they do not replace its archived observations.

This is an isolated implementation experiment. The frozen hardware baseline
`39baefd6d366a2acd9d109141b951e8599530738` and supported 20 MHz release are
unchanged. The candidate source commit is
`afe8051d1f924af1e2615a2442e18985dde910ef`; the new core has SHA-256
`ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39`.

The candidate adds an eight-bit accumulator, addition, XOR and configurable
CRC bit steps to each engine. The loader, two 128-word instruction stores,
pin routing and external interface retain their existing design.

## Result

The fresh physical flow and independent all-corner audit passed. All 28
required metrics pass, including zero reported routing, antenna, GDS DRC
and LVS errors. All nine official Tiny Tapeout layout prechecks passed,
without failures, errors or skips. The final exported netlist is byte-identical
to the routing-stage netlist used in the functional replay.

The [physical design tools](../experiments/hardware_physical/) produced two
records outside this checkout. `hardware_physical_20261028.json` binds the
source and checks to a local archive. `hardware_physical_20261028_manifest.json` lists
the final exports, raw reports, source snapshots, warnings and reproduction
tools. Each archived file was verified after writing. The 108 MiB archive
is retained locally at `results/hardware_physical_20261028_evidence.tar.gz`;
it is not committed or uploaded. The record contains its SHA-256 hash.

| Cell corner | Worst setup slack | Worst hold slack |
| --- | ---: | ---: |
| Fast, 1.32 V, -40 C | +2.835303 ns | +0.148595 ns |
| Typical, 1.20 V, 25 C | +1.810986 ns | +0.346305 ns |
| Slow, 1.08 V, 125 C | +0.039183 ns | +0.700212 ns |

The slow-corner setup margin is narrow: about **39 ps** on the path from
`rst_n` to host readback output `uo_out[4]`. This is residual slack after the
existing 0.25 ns clock uncertainty and 5% timing derating. The reset path
remains timed; no exception was added to remove it. Controlled startup is
part of the board contract, but does not justify waiving this constraint.

The candidate uses the same 6x4 footprint, 1289.28 by 710.64 micrometres.
Routed standard cells occupy about 592,273 square micrometres, or 65.63% of
the core area. The frozen 20 MHz implementation uses 580,339 square
micrometres, or 64.31%. The roughly 2.1% increase includes both the new
logic and optimization for a different clock target; it is not an isolated
measurement of accumulator cost.

## What was tested

The build starts from fresh synthesis using the pinned local LibreLane,
OpenROAD, CMOS5L PDK and Tiny Tapeout template. The clock period changes
from 50 to 25 ns. The I/O delay percentage changes from 20 to 40 to retain
the same absolute 10 ns input and output budgets. All other resolved
settings, including the 6 fF output load, stay unchanged. The three cell
corners use nominal extracted interconnect resistance and capacitance.
The temperatures in the table identify library models, not measured operating
temperatures. This local physical run took about 44 minutes, and the separate
official precheck took about 67 minutes.

The audit checked the effective exported SDC and matched the final GDS,
DEF, LEF, netlists and SPEF to the implementation used for timing. All public
ports have timing constraints and the final reports contain no unconstrained
path labels or unpropagated clocks. Each corner reports 130 unannotated
clock-load outputs; the audit confirms that all 130 are disconnected in the
netlist. No connected unannotated drivers or partially annotated drivers
remain. The earlier frozen layout had 128 such disconnected outputs.

The routed functional replay passed 45 public-pin application cases with
1,278 incoming payload bytes. Firmware computes sums or CRCs from those
bytes without host service between bytes while the second engine transmits
UART. All 582 complete UART frames decoded correctly. The response CSV and
746,916-cycle UART trace match the earlier 40 MHz RTL and mapped-cell runs
byte for byte. A further 7,428 core unit cases passed on RTL at the core
fixture's fixed 50 ns period; those unit cases do not run on the routed
netlist. The 25 ns selection applies to the application fixture.

The application is a controlled fixed-length SPI fixture, not a complete
device model with chip-select abort recovery. Gate replay uses functional
cell models without SDF. Static timing provides separate delay analysis;
the functional replay does not test behavior with those delays applied.

## Adoption limits identified in this first run

Keep 40 MHz experimental. The small remaining setup margin warrants attention
before promoting it to a supported system clock. A later adoption decision
also needs a separate clock and instruction profile:

- At this stage, the [controller](../demo/asic-bringup/continuous.py) and
  [Linux host](../experiments/linux_host_bridge/host.py) required 20 MHz.
  The controller used 20 clocks per microsecond in its timing conversion.
  The later opt-in profile is tested in the separate follow-up linked above.
- The MCP trigger already uses the largest watchdog operand, 4095. Its
  `4095 * 256` clocks last 26.208 ms at 40 MHz, compared with 52.416 ms at
  20 MHz. The existing 50 ms controller active window cannot carry over,
  and the operand cannot simply be doubled. The 20 ms Linux trigger lease
  does not bound subsequent IRQ or I2C latency.
- The production [assembler](../tools/protocol_program.py) and
  [timeout checker](../tools/firmware_timeout.py) reject the new accumulator
  encodings. This experiment uses its own firmware helpers; promotion needs
  matching tooling and controller/Linux regression tests.

The default 20 MHz contract and production instruction guards remain intact.
A passing block implementation does not turn the candidate into a supported
replacement for the existing board profile.

Magic checks the exported GDS. LVS uses routed DEF/LEF extraction with library
SPICE, not transistor extraction directly from the GDS. The flow's KLayout
DRC/XOR and EQY steps remain disabled; the separate official layout precheck
and public-pin replay have their own evidence. Intermediate route-estimation
and unsupported library-rule warnings remain in the archived logs and audit.
The final extracted timing reports have no warnings, and the completed
Magic and official KLayout rule checks report no violations. These final
results do not erase the intermediate warnings.

These are block-level implementation tests. They do not qualify the board,
package, pad delays, power, temperature or manufactured silicon. No released
RTL, adapters, clock setting or remote repository is changed by this experiment.

See the [reproduction guide](../experiments/hardware_physical/README.md) for
the local build, audit, layout check, replay and evidence commands.
