# MCP23017 fixture contact schedule

Source-derived design only; no physical mating, continuity or voltage check has been performed. This schedule belongs only to the MCP fixture. Keep the earlier EEPROM harness separate. Use printed terminal numbers, not a guessed left-to-right mating view.

Each board uses a female enclosed breakout with jack screws; its harness uses a male enclosed breakout with thumbscrews. Ground remains on separate fixed wires. Unused contacts and connector shells remain unconnected.

## HOST: 37 positions, 2 rows

Board: `BRKEAD37F-R`. Harness: `BRKEAD37M-T`. Shell family: DC.

| Contact | Net | Board endpoint |
| ---: | --- | --- |
| 1 | `loader_data[0]` | GP0; Pico physical 1 |
| 2 | `loader_data[1]` | GP1; Pico physical 2 |
| 3 | `loader_data[2]` | GP2; Pico physical 4 |
| 4 | `loader_data[3]` | GP3; Pico physical 5 |
| 5 | `loader_data[4]` | GP4; Pico physical 6 |
| 6 | `loader_data[5]` | GP5; Pico physical 7 |
| 7 | `loader_data[6]` | GP6; Pico physical 9 |
| 8 | `loader_data[7]` | GP7; Pico physical 10 |
| 9 | `loader_request` | GP8; Pico physical 11 |
| 10 | `loader_command[0]` | GP9; Pico physical 12 |
| 11 | `loader_command[1]` | GP10; Pico physical 14 |
| 12 | `loader_acknowledge` | GP11; Pico physical 15 |
| 13 | `status[0]` | GP12; Pico physical 16 |
| 14 | `status[1]` | GP13; Pico physical 17 |
| 15 | `status[2]` | GP14; Pico physical 19 |
| 16 | `status[3]` | GP15; Pico physical 20 |
| 17 | `status[4]` | GP16; Pico physical 21 |
| 18 | `status[5]` | GP17; Pico physical 22 |
| 19 | `status[6]` | GP18; Pico physical 24 |
| 20 | `status[7]` | GP19; Pico physical 25 |
| 21 | `reset_n` | GP20; Pico physical 26 |
| 22 | `trigger` | GP21; Pico physical 27 |
| 23 | `done` | GP22; Pico physical 29 |
| 24 | `sda` | GP26; Pico physical 31 |
| 25 | `scl` | GP27; Pico physical 32 |
| 26 | `policy` | GP28; Pico physical 34 |
| 27 | `pullup_3v3` | 3V3_OUT; Pico physical 36 |

Unused contacts: 28, 29, 30, 31, 32, 33, 34, 35, 36, 37.

## FPGA: 44 positions, 3 rows

Board: `BRKEAD44HDF-R`. Harness: `BRKEAD44HDM-T`. Shell family: DB.

| Contact | Net | Board endpoint |
| ---: | --- | --- |
| 1 | `loader_data[0]` | J1 GP0; female angled 6 / male vertical 5 |
| 2 | `loader_data[1]` | J1 GN0; female angled 5 / male vertical 6 |
| 3 | `loader_data[2]` | J1 GP1; female angled 8 / male vertical 7 |
| 4 | `loader_data[3]` | J1 GN1; female angled 7 / male vertical 8 |
| 5 | `loader_data[4]` | J1 GP2; female angled 10 / male vertical 9 |
| 6 | `loader_data[5]` | J1 GN2; female angled 9 / male vertical 10 |
| 7 | `loader_data[6]` | J1 GP3; female angled 12 / male vertical 11 |
| 8 | `loader_data[7]` | J1 GN3; female angled 11 / male vertical 12 |
| 9 | `loader_request` | J1 GP4; female angled 14 / male vertical 13 |
| 10 | `loader_command[0]` | J1 GN4; female angled 13 / male vertical 14 |
| 11 | `loader_command[1]` | J1 GP5; female angled 16 / male vertical 15 |
| 12 | `loader_acknowledge` | J1 GN5; female angled 15 / male vertical 16 |
| 13 | `status[0]` | J1 GP6; female angled 18 / male vertical 17 |
| 14 | `status[1]` | J1 GN6; female angled 17 / male vertical 18 |
| 15 | `status[2]` | J1 GP7; female angled 24 / male vertical 23 |
| 16 | `status[3]` | J1 GN7; female angled 23 / male vertical 24 |
| 17 | `status[4]` | J1 GP8; female angled 26 / male vertical 25 |
| 18 | `status[5]` | J1 GN8; female angled 25 / male vertical 26 |
| 19 | `status[6]` | J1 GP9; female angled 28 / male vertical 27 |
| 20 | `status[7]` | J1 GN9; female angled 27 / male vertical 28 |
| 21 | `reset_n` | J1 GP10; female angled 30 / male vertical 29 |
| 22 | `clock_probe` | J1 GN10; female angled 29 / male vertical 30 |
| 23 | `sda` | J2 GP18; female angled 14 / male vertical 13 |
| 24 | `scl` | J2 GN18; female angled 13 / male vertical 14 |
| 25 | `irq_n` | J2 GP19; female angled 16 / male vertical 15 |
| 26 | `policy` | J2 GN19; female angled 15 / male vertical 16 |

Unused contacts: 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44.

## RECORDER: 15 positions, 2 rows

Board: `BRKEAD15F-R`. Harness: `BRKEAD15M-T`. Shell family: DA.

| Contact | Net | Board endpoint |
| ---: | --- | --- |
| 1 | `sda` | GP0; Pico physical 1 |
| 2 | `scl` | GP1; Pico physical 2 |
| 3 | `trigger` | GP2; Pico physical 4 |
| 4 | `clock_probe` | GP3; Pico physical 5 |
| 5 | `done` | GP4; Pico physical 6 |
| 6 | `irq_n` | GP5; Pico physical 7 |
| 7 | `policy` | GP6; Pico physical 9 |
| 8 | `reset_n` | GP7; Pico physical 10 |

Unused contacts: 9, 10, 11, 12, 13, 14, 15.

## CONTROLLER: 9 positions, 2 rows

Board: `BRKEAD9F-R`. Harness: `BRKEAD9M-T`. Shell family: DE.

| Contact | Net | Board endpoint |
| ---: | --- | --- |
| 1 | `trigger` | GP2; Pico physical 4 |
| 2 | `done` | GP3; Pico physical 5 |
| 3 | `sda` | GP4; Pico physical 6 |
| 4 | `scl` | GP5; Pico physical 7 |
| 5 | `irq_n` | GP6; Pico physical 9 |

Unused contacts: 6, 7, 8, 9.

## Fixed junctions

Use thirteen independent WAGO 221-415 blocks. All five clamps of each block are electrically common; each listed member receives its own clamp. `h` means harness-side D-sub, `b` board-side D-sub, `e` actual FPGA signal terminal; the number is the D-sub contact from the table above. `g` denotes the stated ground endpoint. Resistor `a`/`b` follow the table below. The two `branch:ground` entries are the ends of one fixed ground wire.

| Block | Net | Side | Members |
| --- | --- | --- | --- |
| RESET-HARNESS | `reset_n` | harness | `h:host:21`, `h:fpga:21`, `h:recorder:8` |
| PROBE | `clock_probe` | harness | `h:fpga:22`, `h:recorder:4` |
| SDA | `sda` | harness | `h:host:24`, `h:fpga:23`, `h:controller:3`, `h:recorder:1`, `r:R_SDA:b` |
| SCL | `scl` | harness | `h:host:25`, `h:fpga:24`, `h:controller:4`, `h:recorder:2`, `r:R_SCL:b` |
| TRIGGER | `trigger` | harness | `h:host:22`, `h:controller:1`, `h:recorder:3` |
| DONE | `done` | harness | `h:host:23`, `h:controller:2`, `h:recorder:5` |
| PULLUP | `pullup_3v3` | harness | `h:host:27`, `r:R_SDA:a`, `r:R_SCL:a`, `r:R_IRQ:a` |
| GROUND-GLOBAL | `ground` | fixed | `g:host`, `g:controller`, `g:recorder`, `branch:ground` |
| GROUND-FPGA | `ground` | fpga | `g:fpga:J1`, `g:fpga:J2`, `r:R_RESET:b`, `r:R_POLICY:b`, `branch:ground` |
| RESET-FPGA | `reset_n` | fpga | `e:fpga:21`, `b:fpga:21`, `r:R_RESET:a` |
| IRQ | `irq_n` | harness | `h:fpga:25`, `h:controller:5`, `h:recorder:6`, `r:R_IRQ:b` |
| POLICY-HARNESS | `policy` | harness | `h:host:26`, `h:fpga:26`, `h:recorder:7` |
| POLICY-FPGA | `policy` | fpga | `e:fpga:26`, `b:fpga:26`, `r:R_POLICY:a` |

All board-side D-sub terminals connect directly to their board endpoints except FPGA contacts 21 and 26, whose physical inputs and pull-down resistors join in RESET-FPGA and POLICY-FPGA. These two resistors must remain with the FPGA when its signal connector is unplugged.

The three Pico ground wires use physical pin 3. FPGA J1 and J2 ground use female-angled pin 3 or male-vertical pin 4. No other power rail joins between boards. The only pull-up supply is HOST physical pin 36 through HOST contact 27.

| Resistor | Value | Lead a | Lead b | Fixed side |
| --- | ---: | --- | --- | --- |
| R_SDA | 4700 Ω | `pullup_3v3` | `sda` | harness |
| R_SCL | 4700 Ω | `pullup_3v3` | `scl` | harness |
| R_RESET | 10000 Ω | `reset_n` | `ground` | fpga |
| R_IRQ | 10000 Ω | `pullup_3v3` | `irq_n` | harness |
| R_POLICY | 10000 Ω | `policy` | `ground` | fpga |

## Direct wires

These twenty signals have only two endpoints and need no junction block.

| Net | Harness terminals |
| --- | --- |
| `loader_data[0]` | `h:host:1` ↔ `h:fpga:1` |
| `loader_data[1]` | `h:host:2` ↔ `h:fpga:2` |
| `loader_data[2]` | `h:host:3` ↔ `h:fpga:3` |
| `loader_data[3]` | `h:host:4` ↔ `h:fpga:4` |
| `loader_data[4]` | `h:host:5` ↔ `h:fpga:5` |
| `loader_data[5]` | `h:host:6` ↔ `h:fpga:6` |
| `loader_data[6]` | `h:host:7` ↔ `h:fpga:7` |
| `loader_data[7]` | `h:host:8` ↔ `h:fpga:8` |
| `loader_request` | `h:host:9` ↔ `h:fpga:9` |
| `loader_command[0]` | `h:host:10` ↔ `h:fpga:10` |
| `loader_command[1]` | `h:host:11` ↔ `h:fpga:11` |
| `loader_acknowledge` | `h:host:12` ↔ `h:fpga:12` |
| `status[0]` | `h:host:13` ↔ `h:fpga:13` |
| `status[1]` | `h:host:14` ↔ `h:fpga:14` |
| `status[2]` | `h:host:15` ↔ `h:fpga:15` |
| `status[3]` | `h:host:16` ↔ `h:fpga:16` |
| `status[4]` | `h:host:17` ↔ `h:fpga:17` |
| `status[5]` | `h:host:18` ↔ `h:fpga:18` |
| `status[6]` | `h:host:19` ↔ `h:fpga:19` |
| `status[7]` | `h:host:20` ↔ `h:fpga:20` |

## Separate calibration

With all boards powered off and all four signal connectors isolated, remove the single `h:host:26` lead from POLICY-HARNESS and move it to PROBE. This is a move, never an added bridge. Use only `mcp_host_probe`, which makes GP28 an input. PROBE then has three used clamps and POLICY-HARNESS has two. The FPGA policy pull-down remains connected.

After calibration, power off and isolate again. Move that same lead back to POLICY-HARNESS and verify continuity before installing trial host firmware. Never load a trial host image with GP28 connected to the FPGA clock output. This is a manual procedure, not a physical interlock.

See [parts and assembly notes](README.md), [machine-readable topology](connectors.json), and the [logical wiring source](../../demo/mcp23017-bringup/wiring.json).
