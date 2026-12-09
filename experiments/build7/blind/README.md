# Three new roles on the same 50 MHz layout

**All three passed the registered functional tests.** One engine took a write and answered a later MDIO read. In two other sessions it accepted display bytes and sent sensor pulses. The same 50 MHz circuit ran each program separately. The only change between roles was the firmware and external test fixture.

| Role | Words out of 512 | What the pins showed | RTL and gate records |
|---|---:|---|---:|
| [MDIO register, 1 MHz](mdio/REPORT.md) | 75 | Four reads returned the four words just written. The target stayed silent for PHY 2 and answered PHY 1 on the next frame. | [1,199 matched](../../../results/build7/blind/mdio/result.json) |
| [TM1637 display writes, 100 kHz](tm1637/REPORT.md) | 52 | The target acknowledged seven bytes, withheld ACK for an unsupported command and accepted the next write. A separate diagnostic returned all three segment bytes. | [274 matched](../../../results/build7/blind/tm1637/result.json) |
| [SENT sensor pulses, 3 µs ticks](sent/REPORT.md) | 155 | Live inputs selected a valid message, a bad CRC and a correct repeat. A decoder using polynomial division rejected just the middle frame. All 27 falling-edge intervals met the 20 ns tolerance. | [62 matched](../../../results/build7/blind/sent/result.json) |

**Scope matters.** MDIO used one synthetic register. Its output changed 70 ns after the launch edge, leaving 930 ns to the next sampling edge. That exceeds the [TI DP83848x device’s 30 ns output-delay limit](https://www.ti.com/lit/ds/symlink/dp83848m.pdf#page=11). The registered test checks Clause 22 transactions at 1 MHz. The TM1637 program handles a fixed-address write sequence. Rejection of the key-read command is a fixture policy. SENT selects from two preassembled payloads and their correct or damaged checksums. The firmware does not compute arbitrary SENT checksums on the fly.

## How the draw worked

I fixed the [candidate pairs and pass criteria](PLAN.md) on [commit 5427ab2](https://github.com/stephenebert/buscraft-submission/commit/5427ab2e5a15b7e0b22b00f1c8ed6d374c7e2815). GitHub recorded the private branch creation at 21:06:39 UTC on December 6, 2026. The scheduled [quicknet round 34595969](https://api.drand.sh/v2/beacons/quicknet/rounds/34595969) followed 72 seconds later. The [two responses and registration record](beacon.json) preserve the draw. The first digest byte was BF in hex. Bits 0, 1 and 2 were all one, selecting the second candidate in each pair. I made no substitutions. The unselected DS1302, Microwire and I²S roles were not tested.

The selection used a future independent beacon. The author chose the six candidates and knew them in advance. The registration was private, so its timing relies on the archived GitHub activity record. The signature authenticates the beacon output. It cannot establish when a private repository was created. The programs and their decoders were developed in the same project.

## What was checked

The [testbench](pins_tb.sv) resets once, uploads through the public loader, reads every instruction back and starts engine 0 once per session. The loader stays idle during traffic. Each decoder reads the public pins independently of the assembler and peer. The checker compares every settled row, including output enables, before accepting a result. Neither model uses propagation delays or a pad model. These are simulated digital observations at one clock phase.

The [saved evidence](../../../results/build7/blind) includes both captures for every session and the hashes of each program and peer schedule. The first registered runs passed without a firmware repair. Each checker also rejected a deliberately altered copy of the recording. MDIO had an inverted reply bit, TM1637 a missing ACK and SENT a shifted closing pulse. The attempt notes and limits are in each role report above.

**Supplemental check after the draw.** I changed only the external inputs and ran the same firmware images again. MDIO read back FA94 and 94FA in place of EDC6 and C6ED. The display diagnostic changed from ED, C6, 12 to FA, 94, 05. SENT reversed the message choices and rejected the damaged ED5B90 frame before accepting it with the right CRC. The three primary runs matched on 1,535 rows, with 1,538 more in these controls. Each count includes the initial and final observations. The six comparisons cover three roles.

## Reproduce

Run these commands from the repository root with Python 3.11 or later. The offline check uses the standard library. It regenerates the firmware and stimuli, checks the frozen inputs, decodes both sets of captures and repeats the negative controls.

~~~sh
python3 -B -m experiments.build7.blind.draw
python3 -B -m experiments.build7.blind.verify
~~~

For the optional BLS signature and wrong-round check, install py-ecc 8.0.0 in an isolated environment and run `python3 -B -m experiments.build7.blind.verify_beacon`. The [quicknet public key](https://api.drand.sh/v2/beacons/quicknet/info) is pinned in that checker.

For new simulations, install Icarus Verilog and put iverilog and vvp on PATH. Download [Buscraft-physical.zip](../../../docs/current-release.md) from the Buscraft review package. Set B7_PHYSICAL to its absolute filename. The runner checks the original hosted archive, netlist and model hashes. It needs fresh output directories.

~~~sh
export B7_PHYSICAL="$HOME/Downloads/Buscraft-physical.zip"
for role in mdio tm1637 sent
do
  python3 -B -m experiments.build7.blind.run "$role" --gates --out "build/trial/$role"
  python3 -B -m experiments.build7.blind.run "$role" --gates --alternate --out "build/trial/$role-alt"
done
python3 -B -m experiments.build7.blind.verify --root build/trial
~~~

The [pre-draw record](beacon.json) identifies the earlier private registration. This repository’s [review tag](https://github.com/stephenebert/buscraft-asic/tree/buscraft-review-build7-quad) includes the hardware, firmware and recordings. This trial adds no RTL, assembler changes or replacement layout.
