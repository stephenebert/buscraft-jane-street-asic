# ULX3S EEPROM preparation result

The source-defined **ULX3S v3.1.7 / LFE5U-85F-6BG381C** profile now produces
a routed FPGA bitstream locally on the Mac. It passes the required 20 MHz
internal timing target. This completes the FPGA software preparation step;
the three Pico firmware roles and physical validation remain. No board was
purchased, detected, programmed or measured.

The record (`results/ulx3s_eeprom_build.json`, not included) binds the final run to
`c8a0be30cb4f4176bf8216fa2991a5b3ab5f787d` and the pinned native
[runtime](../../../fpga/ulx3s/runtime-lock.json). The ASIC RTL, physical-design inputs,
70 earlier result records and five unrelated I2C working files are unchanged.
The [build instructions and wiring profile](../../../fpga/ulx3s/README.md) describe
reproduction, header orientation, voltage checks and later SRAM programming.

## Evidence

| Check | Observed result |
| --- | --- |
| Public-interface digital simulation | 358 checks pass, through the real loader and resolved pads |
| Clock configuration | 25 MHz oscillator, PLL dividers 5/4/30, 600 MHz VCO, derived 20 MHz core |
| Routed internal timing | nextpnr estimates 89.71024 MHz achievable against the 20 MHz constraint |
| Package IO | All 30 cells match mapped balls and package-database sites |
| Used logic | 1065 TRELLIS_COMB, 183 TRELLIS_FF, 16 TRELLIS_RAMW; one PLL and one DCCA |
| Bus pads | Two bidirectional cells with constant-low output data, dynamic release and connected input feedback |
| Report checker | 10 tests pass: valid output accepted; nine targeted corruptions rejected |
| Behavioral fault controls | Two faulty wrapper copies rejected at intended reset/drive checks |
| Existing-output refusal | Nonzero exit; all 21 output files remain byte-identical |
| Artifact binding | All 20 original manifest entries verified |
| Compressed bitstream | 295,591 bytes; SHA-256 in the record |

The final run completed in 5.17 seconds using the already
installed toolchain, including its before/after byte inventory. That excludes
downloading tools, source research, implementation and review. An earlier
exploratory 29-pad run also passed; the final run adds an explicit low drive
on the board's shutdown control. Those outputs are retained. A later review caught a doubled shell-continuation
backslash in the guide. The corrected guide was committed and the build rerun
in a fresh directory; bitstream bytes are identical, and both committed builds
are preserved. The current archive contains the corrected guide.

The Yosys logs retain its limited-tristate and experimental ABC9-export
warnings. The actual routed SDA/SCL cells are inspected, including their
constant-zero data inputs; the build does not interpret a generic tristate
warning as proof of a correct physical pad. nextpnr reports no warning/error.

## What changed

The EEPROM-only board wrapper guards against accidental high-drive firmware,
masks SDA/SCL, ACK, status and the diagnostic probe immediately on reset or
PLL-lock loss, and waits three clock edges before releasing core reset. A
1 MHz diagnostic probe allows a later recorder to check the 20 MHz timebase.
P2/P3 are physically absent and read high; the original generic wrapper and
ASIC remain available unchanged. No EEPROM program word or watchdog changed.

The pin map is pinned to v3.1.7 source and cross-checked against PCB nets,
schematic, vendor CSV and matching official constraints. Two traps were
resolved before the final run: Wi-Fi enable is J5 for this revision, not the
older F1 location; male vertical and female angled connectors swap adjacent
odd/even header numbers. The actual purchased board must still be inspected.
The profile explicitly quiesces Wi-Fi, SDRAM controls and shutdown.

The behavioral controls compile isolated faulty copies and then require a
specific observable failure. Removing asynchronous reset clearing exposes
stale readiness/ACK after reset without clock edges. Allowing driven-high
bus output produces digital contention against a peer pulling low. These
controls support the testbench's sensitivity; they are not physical failures.
The separate report controls reject low/missing/misconstrained clock evidence,
wrong balls or actual sites, driven-high bus data, omitted async timing, wrong
PLL division and missing IO.

## Limits and next step

The estimated maximum frequency is an internal routed timing result, not a
measured oscillator speed or permission to operate the design at that speed.
The core is configured for 20 MHz. Three asynchronous timing groups remain
visible; external GPIO setup/hold, recovery/removal, metastability MTBF, analog
PLL operation and bus rise times are unverified. Simulation injects an ideal
lock signal and ideal pull-ups. It does not model a complete physical board.

No reset or bitstream-loading claim is made for an uninspected board or a
different PCB revision. Check the actual seller revision before purchase;
an older board needs a separately checked profile. The SRAM programming
command is documented from pinned sources but was not executed.

Next, implement the separate Pico host, controller and input-only recorder
with bounded local service and timestamps. Preserve the existing 58-word
image, single watchdog and frozen device/driver conditions. Replay the ported
model/transport against RTL before physical bring-up, as described in the
[hardware plan](eeprom-hardware-plan.md). This build strengthens readiness;
it does not add an originality claim or imply competition selection.

A local archive at `build/ulx3s-eeprom-preparation-c8a0be3.zip` contains the
bitstream, logs, source snapshots, notices and test evidence. Its hash is in
the record. It excludes tool binaries and vendor PDFs; no release is published.
