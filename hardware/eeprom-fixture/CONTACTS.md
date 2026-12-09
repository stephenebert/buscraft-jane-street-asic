# Connector contact schedule

Design only. Verify continuity unpowered before use. Numbers below are the printed D-sub terminal numbers; do not infer them from plug orientation. Ground remains on separate fixed wires. Standard two-row 15-pin D-sub is required for RECORDER; VGA is not interchangeable.

## HOST: 37 positions

Board side: `BRKEAD37F-R`. Harness side: `BRKEAD37M-T`.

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
| 26 | `clock_probe` | GP28; Pico physical 34 |
| 27 | `pullup_3v3` | 3V3_OUT; Pico physical 36 |

Unused contacts: 28, 29, 30, 31, 32, 33, 34, 35, 36, 37. Leave them and the shell unconnected.

## FPGA: 25 positions

Board side: `BRKEAD25F-R`. Harness side: `BRKEAD25M-T`.

| Contact | Net | Board endpoint |
| ---: | --- | --- |
| 1 | `loader_data[0]` | J1 GP0; female-angled 6 / male-vertical 5 |
| 2 | `loader_data[1]` | J1 GN0; female-angled 5 / male-vertical 6 |
| 3 | `loader_data[2]` | J1 GP1; female-angled 8 / male-vertical 7 |
| 4 | `loader_data[3]` | J1 GN1; female-angled 7 / male-vertical 8 |
| 5 | `loader_data[4]` | J1 GP2; female-angled 10 / male-vertical 9 |
| 6 | `loader_data[5]` | J1 GN2; female-angled 9 / male-vertical 10 |
| 7 | `loader_data[6]` | J1 GP3; female-angled 12 / male-vertical 11 |
| 8 | `loader_data[7]` | J1 GN3; female-angled 11 / male-vertical 12 |
| 9 | `loader_request` | J1 GP4; female-angled 14 / male-vertical 13 |
| 10 | `loader_command[0]` | J1 GN4; female-angled 13 / male-vertical 14 |
| 11 | `loader_command[1]` | J1 GP5; female-angled 16 / male-vertical 15 |
| 12 | `loader_acknowledge` | J1 GN5; female-angled 15 / male-vertical 16 |
| 13 | `status[0]` | J1 GP6; female-angled 18 / male-vertical 17 |
| 14 | `status[1]` | J1 GN6; female-angled 17 / male-vertical 18 |
| 15 | `status[2]` | J1 GP7; female-angled 24 / male-vertical 23 |
| 16 | `status[3]` | J1 GN7; female-angled 23 / male-vertical 24 |
| 17 | `status[4]` | J1 GP8; female-angled 26 / male-vertical 25 |
| 18 | `status[5]` | J1 GN8; female-angled 25 / male-vertical 26 |
| 19 | `status[6]` | J1 GP9; female-angled 28 / male-vertical 27 |
| 20 | `status[7]` | J1 GN9; female-angled 27 / male-vertical 28 |
| 21 | `reset_n` | J1 GP10; female-angled 30 / male-vertical 29 |
| 22 | `clock_probe` | J1 GN10; female-angled 29 / male-vertical 30 |
| 23 | `sda` | J2 GP18; female-angled 14 / male-vertical 13 |
| 24 | `scl` | J2 GN18; female-angled 13 / male-vertical 14 |

Unused contacts: 25. Leave them and the shell unconnected.

## RECORDER: 15 positions

Board side: `BRKEAD15F-R`. Harness side: `BRKEAD15M-T`.

| Contact | Net | Board endpoint |
| ---: | --- | --- |
| 1 | `sda` | GP0; Pico physical 1 |
| 2 | `scl` | GP1; Pico physical 2 |
| 3 | `trigger` | GP2; Pico physical 4 |
| 4 | `clock_probe` | GP3; Pico physical 5 |
| 5 | `done` | GP4; Pico physical 6 |
| 6 | `loader_request` | GP5; Pico physical 7 |
| 7 | `loader_acknowledge` | GP6; Pico physical 9 |
| 8 | `reset_n` | GP7; Pico physical 10 |

Unused contacts: 9, 10, 11, 12, 13, 14, 15. Leave them and the shell unconnected.

## CONTROLLER: 9 positions

Board side: `BRKEAD9F-R`. Harness side: `BRKEAD9M-T`.

| Contact | Net | Board endpoint |
| ---: | --- | --- |
| 1 | `trigger` | GP2; Pico physical 4 |
| 2 | `done` | GP3; Pico physical 5 |
| 3 | `sda` | GP4; Pico physical 6 |
| 4 | `scl` | GP5; Pico physical 7 |

Unused contacts: 5, 6, 7, 8, 9. Leave them and the shell unconnected.
