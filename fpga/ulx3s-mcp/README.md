# ULX3S profile for the MCP23017 effect demonstration

This separate profile exposes the existing core's IRQ output and policy input.
The EEPROM profile and production ASIC RTL are unchanged. It targets ULX3S
v3.1.7 with LFE5U-85F-6BG381C and the same pinned local macOS ARM64 tool suite.
No board has been programmed or measured.

| Signal | Core pin | Board net | FPGA ball | J2 schematic female/angled pin | J2 male/vertical pin |
| --- | --- | --- | --- | --- | --- |
| SDA | P0 | GP18 | H18 | 14 | 13 |
| SCL | P1 | GN18 | H17 | 13 | 14 |
| IRQ, active low | P2 | GP19 | F17 | 16 | 15 |
| Clear policy, high selects clear | P3 | GN19 | G18 | 15 | 16 |

The full 32-pad assignment is in `pin-map.json`. Existing loader, status,
reset, clock-probe and board-quiescence assignments are retained. New signals
are in fixed 3.3 V bank 2. Physical connector orientation and assembly still
require inspection and continuity checks; do not infer wire positions from an
uninspected product photograph. Header pins 39/40 carry 5 V and are not used.

SDA/SCL always expose open-drain outputs, even under an incorrect downloaded
program. IRQ drives high or low only when enabled; STOP, reset and PLL loss
release it. Use an external 10 kΩ IRQ pull-up to the designated 3.3 V rail so
released IRQ is inactive. IRQ feedback comes from its resolved pad. Policy is
physically input-only: core P3 output/enable is not connected to a driver.
Its LPF weak pull-down is supplemental; provide an external 10 kΩ pull-down
and have the model host actively drive it before a response starts. The policy
must remain stable throughout the selected data byte. This is debugger control,
not an MCP23017 GPIO input.

The wrapper preserves the three-clock board reset/PLL release qualifier and
the core's own reset qualifier. Raw reset or loss of lock immediately releases
all protocol pads and masks status, ACK and clock probe, even with a stopped
clock. Readiness release still requires resumed clock edges. Core reset clears
program validity, so the host reloads and explicitly starts the program.

Offline build, public-wrapper simulation, place/route, pad checks and packing:

```sh
python3 fpga/ulx3s-mcp/build.py \
  --board-sources build/ulx3s-research/v3.1.7 \
  --output-dir build/ulx3s-mcp-build-01
```

Choose a fresh output directory. The build snapshots and hashes actual working
files and records the baseline commit; it does not misrepresent new files as
committed source. `firmware.hex` contains the demonstrated 63-word program,
generated from the existing Python assembler. Every word enters through the
public loader in `tb_mcp_wrapper_gate.v`; no core state is forced or inspected.
The test checks two-byte clearing/preserving selections, exact IRQ-edge delay,
policy feedback and input-only behavior, open-drain protection, and stopped-
clock reset/PLL-loss release. The reusable `tb_mcp_wrapper.v` exposes the same
public interface for the native MCU-facing harness.

`board-sources.json` binds primary board files at commit
`cc1817d28f9d111e109465ecef8577c49e9a100f`:
[PCB](https://github.com/emard/ulx3s/blob/cc1817d28f9d111e109465ecef8577c49e9a100f/ulx3s.kicad_pcb),
[vendor pin table](https://github.com/emard/ulx3s/blob/cc1817d28f9d111e109465ecef8577c49e9a100f/doc/ECP5U85Pinout.csv),
and [primary LPF](https://github.com/emard/ulx3s/blob/cc1817d28f9d111e109465ecef8577c49e9a100f/doc/constraints/prototype/ulx3s_v316.lpf).
`verify_sources.py` checks every assigned FPGA/header pad and vendor bank and
cross-checks the new two assignments against the LPF. The board's manual
documents the alternate header numbering convention. PLL code remains the
existing unchanged `../ulx3s/ulx3s_pll.v`; its upstream notice and board-source
license are retained in `THIRD_PARTY.md`.

Digital wrapper checks and internal 20 MHz place/route timing do not measure
external GPIO timing, analog PLL behavior, bus capacitance, rise times,
metastability, MCU scheduling, or physical interrupt delay. This profile is
one preparation component; it does not make the complete bench purchase-ready.
