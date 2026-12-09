# Manufactured-chip validation plan

> Historical record. Some paths below refer to files in the original engineering workspace. For the selected design, see the [reviewer guide](../../reviewer-start.md).

> Historical plan for the original single-engine design. The source hashes,
> loader interface and pending stages below are preserved for that revision.
> For the selected Buscraft circuit, use the [current build and bring-up
> guide](../../build-and-bringup.md), its linked loader examples and the
> [current physical review](physical-bringup-review.md). Do not use this
> historical plan's pin assignments or commands to wire or operate Buscraft.

Prepared October 2, 2026. **Every physical stage below is pending.** This is a
procedure and evidence record to complete after a chip is fabricated, not a
manufacturing certificate. FPGA/Pico results validate a separate prototype;
they do not measure the CMOS5L chip, its pads, package or shuttle integration.

## Bound pre-silicon evidence

The October hosted record (`results/hosted_ci_retry_20261001.json`) identifies
tested commit `2e23f1196f7674fc398c9fd864e2e290b8e9252c`. Its ten audited
source/config/workflow/test inputs still match the working files inspected at
local commit `80af9335497d964e0ca6dff0cb8847675fff3955`. The recorded 6×4 CMOS5L
implementation passes 28 physical checks across three timing corners, nine
official prechecks and 15 functional gate-level tests. Static timing targets
50 ns (20 MHz); the gate tests do not use SDF. These are block-level results,
not final shuttle signoff or measured operating limits.

| Frozen item | SHA-256 |
| --- | --- |
| `src/project.v` | `d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c` |
| `src/programmable_output.v` | `c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a` |
| `src/config.json` | `e9634783359ff3dd48a2e118a394484157dd53ccaa1551fd1de5db920c2d9bf1` |
| `info.yaml` | `0e69e88168efad00f47f2e6e749cea9c8aea3dac2440b91b63474e4e60cdb3a4` |
| Packaged GDS | `e5c193eb3a46cba0b8a378291e776fef60f7398866d7ac67df13736ee8d8c077` |
| Packaged netlist | `54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30` |

The report locates the saved artifacts and their exact hashes. The latest
read-only check also matched all four bound audit records, four key physical
evidence files, eight flow/submission product files and six artifact/log ZIPs.
Freeze a new identity and repeat affected checks if implementation inputs change.

## Prerequisites before powering or driving signals

Obtain the actual shuttle project identity, final integrated design revision,
board schematic/revision, chip/package orientation and approved SDK revision.
Record Tiny Tapeout's integration acceptance and any reported foundry/shuttle
signoff; passing our precheck alone cannot supply either approval.

Use the final documentation to specify allowed supplies, I/O levels, drive
limits, clock/reset requirements, power sequencing and environmental limits.
Do not substitute FPGA 3.3 V wiring, STA corner labels or a cell-library reset
pulse constraint for package-level limits. Record a source for every limit.
Resolve clock/reset/enable and loader ownership before selecting the project.
Review the [startup contract](asic-reset-interface.md) against that interface.

The [startup helper](../../../demo/asic-startup/README.md) currently targets SDK
`d485c7a9986336024e35d790568fca33be1c5665`; its compatibility declarations are
operator assertions. It is not a board-identification or automatic setup tool.
Keep peers isolated until the actual board's power, pin directions and idle
levels have been checked. Select instruments and current limits from the final
hardware documentation; this plan does not invent them.

## Minimum first-chip sequence

Run in order. Use `pending`, `pass` or `fail` for each row and retain the raw
record. A missing prerequisite or measurement remains pending, never pass.

| Stage | Observation required for acceptance | Status |
| --- | --- | --- |
| Identity and integration | Record actual device/board identity, selected project, SDK, program and integrated-design references; reconcile them with the frozen submission. | pending |
| Power and isolation | Record supply voltage and current, continuity, pin ownership and idle levels; each satisfies the approved board/chip limits before connecting peers. | pending |
| Controlled startup | Execute the reviewed sequence with REQ=0: ten reset-low clocks, LOW-clock release and three idle clocks. Observe zero status/ACK and released protocol outputs using an electrically appropriate fixture. | pending |
| Loader and replacement | Complete every REQ/ACK handshake; load and run two distinct programs and observe their different expected outputs. STOP halts execution; CLEAR and reset invalidate the program, and a subsequent START cannot execute those invalidated words. Retain loader-error and execution-fault status. | pending |
| UART | Run a frozen UART transmit program and independently decode the exact bytes, framing and intervals; then inject a known byte into the UART receive program and compare snapshot readback. | pending |
| SPI | Run the existing mode-0 master against a known peer; compare exact transmit/receive bytes, CS and clock edges. Use a separate target trial if target operation is to be claimed. | pending |
| I2C | Use the existing bounded controller program with a known peer; record address/data, ACK and deliberate NACK, START/STOP and released-bus behavior. Use approved pull-ups and measure rise times. | pending |
| Pause and continuation | Observe the intended pin hold, running+event status and stable receive snapshot; resume and verify the exact subsequent wire transaction, with no duplicate or missing byte. | pending |
| Watchdog and reset | With a continuous measured core clock and a declared watchdog program, stop host service; measure release and fault status. Separately assert reset while the clock is stopped, then verify controlled restart and required reload. | pending |

Use the command definitions in the [datasheet](../../info.md) and
[ISA/loader specification](programmable-io.md). Command 0 sets load address;
commands 1/2 stage low and commit high instruction bytes. Command 3 selects
STOP (data 0), START (1), CLEAR (2), RX low/high readback (3/4) or RESUME (5).
Data/command remain stable through ACK; the helper performs startup only and
does not implement program loading. Adapt and review the actual board loader
before attempting these trials; no complete silicon runner is claimed here.

Freeze generated words and expected bytes/edges before each trial, using
[UART generation](../../../tools/uart_program.py),
[protocol generation](../../../tools/protocol_program.py) and the existing
[verification cases](../../../test/README.md) as references. Start with approved
conservative timing. Attempt the design's 20 MHz target only within the final
board/chip specification, and measure the actual clock. Protocol generator
limits and measured fixture delays remain part of each result.

## Characterization and retained record

After the smoke suite, predeclare the clocks and supplies to be
measured within approved limits, plus the available device count and repetitions.
Record actual readings and failures at every attempted point. Measure pad timing,
bus rise/fall times, IRQ/hold-release delay and host service margins separately
from functional byte checks. A later MCP23017 silicon demo needs a reviewed
chip-specific adapter; the ULX3S bitstream and pin map are not that adapter.

For each run save: operator/date; chip and board identifiers; tool/SDK and source
hashes; program words; wiring revision; instrument settings/calibration;
approved limit sources; measured voltage/current/clock; raw captures
and logs; per-stage status; failure reason; and any change before a repeat.
Keep failed attempts. A passing nominal trial supports only that device and
tested configuration. Several samples can expose variation, but no sample count
here establishes manufacturing yield, lifetime reliability or unrestricted timing.

**Completion:** the FPGA bench, final shuttle signoff and measured silicon
results are separate records. This plan is complete as preparation; every
physical acceptance field stays pending until its evidence exists.
