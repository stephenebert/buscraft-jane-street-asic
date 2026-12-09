# Earlier ULX3S EEPROM fixture

For the 50 MHz submission, see the [ULX3S simulation](../build7/README.md).

This is a preparation image for **ULX3S v3.1.7 with LFE5U-85F-6BG381C**,
using the earlier single-engine RTL at 20 MHz. It exposes the parallel
loader and two I²C pads. Both pads can only sink low or release; the ASIC's
generic four-pin interface is adapted by the board wrapper. This profile is for the
EEPROM demonstration, not the SPI/UART pin interface. P2/P3 have no board pads
and read high. No physical board has been programmed or measured.

## Build locally

Use a full checkout with these build inputs committed, Python 3.9 or newer,
and the macOS ARM64 OSS CAD Suite identified in [runtime-lock.json](runtime-lock.json).
The suite archive is linked there with its SHA-256. Extract it to
`build/tools/oss-cad-suite`, or pass `--suite /absolute/path/to/oss-cad-suite`.
The script verifies the installed tool-tree bytes and refuses changed build
inputs or an existing output directory. It performs no downloads and never
opens USB, invokes a programmer, or uses SSH. From the repository root:

```sh
python3 fpga/ulx3s/build.py --output-dir build/ulx3s-board-new
python3 fpga/ulx3s/test_build.py --build-dir build/ulx3s-board-new
```

The output includes `eeprom-ulx3s.bit`, source/runtime hashes, command logs,
synthesized and routed netlists, the detailed timing report, pin audit and
notices. `result.json` appears only after all gates pass. If a stage fails,
keep that directory and use a new one after a correction. This pinned build
is macOS ARM64 preparation; the existing Linux reviewer container remains
a separate simulation workflow. No cross-host bitstream identity is claimed.
Choose another fresh name if `build/ulx3s-board-new` already exists; preserve
all previous outputs.

The already qualified saved image for the current reset implementation is
`build/reset-fpga-qualification-02/fpga-build/candidate-eeprom-ulx3s.bit`, with
SHA-256 `5b9a7c0b214b76488caf51b83e3eed25ac502a87d63c6cea92a672256bb163f4`.
Its original qualification report (`build/reset-fpga-qualification-02/report.json`)
has SHA-256
`fd3b61d75274e3aee107c74b18c0d862ac2b248832e8e7ab8667b5867e58e35c`;
the tracked [qualification record](../../results/reset_qualification.json)
binds that report. The image's top-level source hash is
`d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c`.
The [current binding audit](../../docs/archive/reviews/parts-readiness-update.md#fpga-image-and-firmware-binding)
checked the production source, FPGA inputs and saved image against this record.
The fresh build commands above create a separate image/report; they do not
recreate or replace this saved qualification record. Keep earlier
`ulx3s-board-01`/`02` images and results as historical evidence.

The checks require public-interface simulation, all package pins matched to
the actual routed sites, constant-low bus pad data with input feedback,
static peripheral controls and the real PLL dividers. nextpnr must derive
20 MHz from the constrained 25 MHz oscillator and meet that internal target.
No force, timing-allow-fail, unconstrained-port or false-path option is used.
The two expected Yosys tristate warnings are addressed by checking both final
bidirectional IO cells; its experimental ABC9 exporter warning is retained.

## Clock, reset and interface

The generated PLL uses input divider 5, feedback divider 4 and output divider
30: 600 MHz VCO, 20 MHz output. The host reset does not reset the PLL. Loss
of lock or host reset immediately masks the bus, ACK, status and probe, even
without another clock edge. After reset is released with lock stable, the
wrapper's internal `ready` rises after three 20 MHz edges. The current ASIC then
holds its internal reset for two additional edges: its qualified reset releases
after edge five. Program validity is cleared during these reset clock edges.
The wrapper's `ready` is not an exported board pin or proof that both extra
edges have elapsed. In the qualified digital startup, the first probe rising
edge occurs at edge thirteen. The probe divides the core clock by 20 and can
have a truncated pulse during reset/lock loss; it is diagnostic only.

Return request, command and data to zero while holding reset before rearming.
The implemented Pico host holds reset low for 10 µs, waits 5 µs after release
(100 core cycles at 20 MHz), then provides 1 µs data/command setup before its
first request toggle. Retain these waits. The qualification replay covers this
sequence with an ideal running clock and stable lock; it does not establish
physical PLL lock. Perform the bring-up procedure's separate 1 MHz probe
calibration before trial firmware. A missing probe is a failed calibration;
do not proceed to a trial, and return to the held-reset/isolation procedure.

The host must obey the [bundled-data contract](../../docs/archive/notes/programmable-io.md):
data and command stable for at least one core clock before request changes,
and held until matching ACK. Poll status to confirm operation success. The
Pico host, controller, eight-channel recorder and calibration firmware have
been built, and the [bring-up software and case bundles](../../demo/eeprom-bringup/README.md)
are prepared. Physical service-time measurements are still pending.
The original 58-word EEPROM program and fixed 13.1072 ms watchdog are unchanged.

Internal timing closure does not prove external setup/hold, metastability MTBF,
I²C rise time or analog PLL behavior. Request and bus inputs have two-stage
synchronizers; loader data/command rely on the bundled-data contract. Status,
ACK and probe are asynchronous to a Pico. The timing report retains all three
async path groups rather than silently excluding them. Physical capture must
verify clock frequency, reset behavior and bus timing later.

## Wiring profile: inspect the actual board first

The map is derived from the official **v3.1.7** PCB, schematic, vendor pinout
and the v316 LPF explicitly covering v3.1.6/v3.1.7.
[Source hashes and URLs](board-sources.json), [machine-readable map](pin-map.json),
and [attribution](THIRD_PARTY.md) accompany it. The purchased board's revision,
FPGA marking, headers and rails must match before any wiring or programming.
Wi-Fi enable is **J5 on v3.1.7**, whereas older v3.0.x uses F1. Do not silently
reuse this profile for a different revision. The
[parts readiness update](../../docs/archive/reviews/parts-readiness-update.md) records current
offers. The subsequent [v3.1.8 compatibility review](../../docs/archive/notes/ulx3s-v318-compatibility-review.md)
supports a standard v3.1.8 purchase, subject to the actual fitted headers.
Record that separate source review and the unit's revision before loading;
the historical v3.1.7 qualification and pin map remain unchanged.

The schematic numbers a female 90-degree connector. A male vertical header
**swaps adjacent odd/even numbers**. The table provides both conventions.
Identify the named board nets and connector view; do not assume a cable stripe
or square pin-1 pad. On the inspected PCB, J1's pin-1/2 end is nearest GP/GN0;
J2's is nearest GP/GN14, with ground at pins 3/4 before that first signal pair.
A photograph and continuity check of the actual connector must settle the
mating-face orientation before use.

| Signal | Board net | Ball | Header | Female angled pin | Male vertical pin |
| --- | --- | --- | --- | ---: | ---: |
| `loader_data[0]` | GP0 | B11 | J1 | 6 | 5 |
| `loader_data[1]` | GN0 | C11 | J1 | 5 | 6 |
| `loader_data[2]` | GP1 | A10 | J1 | 8 | 7 |
| `loader_data[3]` | GN1 | A11 | J1 | 7 | 8 |
| `loader_data[4]` | GP2 | A9 | J1 | 10 | 9 |
| `loader_data[5]` | GN2 | B10 | J1 | 9 | 10 |
| `loader_data[6]` | GP3 | B9 | J1 | 12 | 11 |
| `loader_data[7]` | GN3 | C10 | J1 | 11 | 12 |
| `loader_request` | GP4 | A7 | J1 | 14 | 13 |
| `loader_command[0]` | GN4 | A8 | J1 | 13 | 14 |
| `loader_command[1]` | GP5 | C8 | J1 | 16 | 15 |
| `loader_acknowledge` | GN5 | B8 | J1 | 15 | 16 |
| `status[0]` | GP6 | C6 | J1 | 18 | 17 |
| `status[1]` | GN6 | C7 | J1 | 17 | 18 |
| `status[2]` | GP7 | A6 | J1 | 24 | 23 |
| `status[3]` | GN7 | B6 | J1 | 23 | 24 |
| `status[4]` | GP8 | A4 | J1 | 26 | 25 |
| `status[5]` | GN8 | A5 | J1 | 25 | 26 |
| `status[6]` | GP9 | A2 | J1 | 28 | 27 |
| `status[7]` | GN9 | B1 | J1 | 27 | 28 |
| `reset_n` | GP10 | C4 | J1 | 30 | 29 |
| `clock_probe` | GN10 | B4 | J1 | 29 | 30 |
| `sda` | GP18 | H18 | J2 | 14 | 13 |
| `scl` | GN18 | H17 | J2 | 13 | 14 |

J1 banks 0/7 use the selectable `2V5_3V3` rail: the pinned design populates
RV3 (0 Ω to 3.3 V) and leaves RV2 (2.5 V selection) empty. Verify assembly and
measure 3.3 V before connecting the Pico. SDA/SCL are on fixed 3.3 V bank 2.
Use common ground, one designated 3.3 V rail for two external 4.7 kΩ bus
pull-ups, and a 10 kΩ external reset pull-down. The LPF's weak reset pull-down
is supplemental. Disable Pico internal bus pulls; start with short wires at
100 kHz. Do not join boards' 3.3 V regulator outputs. Power down to change
wires and do not drive an unpowered board. J2 pins 39/40 are **5 V**, not GPIO;
keep them out of the signal harness. Both headers offer ground at pin pairs
3/4, 21/22 and 37/38.

The oscillator uses G2. Wi-Fi is held disabled at J5; SDRAM clock and clock
enable are low at F19/F20 and chip select is high at P20. Configuration flash
remains reserved for the FPGA configuration interface. Shutdown is held low
at G16, with a weak pull-down, to avoid an unspecified unused-pad default on
the board's power-off control. Other board functions
are uninstantiated; their electrical behavior has not been measured.

## Later: volatile programming and first power-up

This is an instruction for after board inspection and fixture assembly;
the build script does not perform it. Use the board's **US1** main micro-USB
connector (FT231X/JTAG) with a data cable. US2 connects to FPGA USB signals;
it is not this programming path. With peripherals disconnected and reset
held low, a reviewed matching board can load the saved qualified image into
volatile SRAM. First check the file's SHA-256 against the value/report above
and save the actual hash with the load record. From the repository root:

```sh
build/tools/oss-cad-suite/bin/openFPGALoader -b ulx3s -m build/reset-fpga-qualification-02/fpga-build/candidate-eeprom-ulx3s.bit
```

The pinned loader is v1.1.1; `-m` selects SRAM, as documented in its
[upstream instructions](https://github.com/trabucayre/openFPGALoader/blob/85be4fa02b2dd6a83716d7dfac3d25bbd260ff7b/doc/guide/first-steps.rst).
The connector distinction is in the
[pinned board manual](https://github.com/emard/ulx3s/blob/cc1817d28f9d111e109465ecef8577c49e9a100f/doc/MANUAL.md).
Do not add `-f` (flash) or
select `ulx3s_dfu`/`ulx3s_esp`. Power cycling reloads any preexisting flash
image, so hold reset and keep the harness disconnected across power changes
until the intended volatile image has been reloaded. Before controller traffic,
check rails, idle bus release, ACK/status reset, the stable 1 MHz probe and
reset release again with a passive capture. This is a proposed bring-up
sequence, not an observed programming result.

Follow the [bench checklist](../../docs/archive/notes/eeprom-bench-checklist.md),
[wiring guide](../../docs/archive/peripherals/eeprom-wiring-guide.md) and
[completed bring-up preparation](../../demo/eeprom-bringup/README.md) for the
three Pico roles, calibration, collector-controlled arming and seven trial
cases. Their firmware and case bundles exist; procurement, connector assembly,
board inspection and independent physical captures remain. Preserve the
separate FPGA load hash, command, tool version and full output with each trial;
the Pico case manifest does not attest the FPGA image. No physical programming
or timing result is claimed by these preparation records.
