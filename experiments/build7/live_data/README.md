# One fixed program, two unknown values

**All 30 first submissions passed.** In each trial a peer clocked a byte into
a running engine. The program converted it to the assigned output without a
second loader command. For example, the 499-word USB Power Delivery program
took F1 and then 18 hex in separate boots. It computed the packet CRC in
firmware, encoded the nibbles and drove the line. An external decoder recovered
each data object and CRC. The two boots used the same image.

The previous study let the author know the data before assembly. Here the
**input bytes** were new. The 30 formats and grading rules were known. This
shows live encoding of one variable field or a specified function of that
field. It does not show that the peripheral can accept arbitrary packets,
negotiate a connection, or run all 30 roles concurrently.

## What ran

The order follows the [original catalog](../census/roles.tsv) and its
signed draw. Links in the table lead to the earlier generators and settings.
I gave the [AI tools](../../../README.md#firmware-authors) three separate assignments, programs [1–10](group_a.py), [11–20](group_b.py)
and [21–30](group_c.py). All three used the existing production assembler. All ten
first-group images fit, clearing the five-image continuation threshold.
Authors could debug with 35 and CA hex before submitting. The score counts
the first locked hand-in, including those development iterations.

Each row passed both hidden inputs in functional RTL and on the hosted
gate netlist. Every full pin history matched its peer. Each of 60 independent
sigrok decodes matched the requested data and rejected the swapped expectation.
Each program used at most 512 words including the shared receive loop and
park instruction. Fourteen used more than 128 words in this implementation.

The scale column multiplies the captured timestamps **before decoding**.
Twenty roles used recorded time. For ten accelerated traces, the result
describes encoding at the declared scale. Distinct traces are a separate
256-input model check described below.

| Order | Role | Words | Hidden bytes in hex | Time scale | Distinct model traces |
|---:|---|---:|---|---:|---:|
| 1 | [avr_pdi](../census/avr_pdi.py) | 71 | 9E, B0 | 1× | 256 |
| 2 | [usb_signalling](../census/usb_signalling.py) | 394 | B0, CC | 1× | 256 |
| 3 | [dmx512](../census/dmx512.py) | 42 | 8C, D3 | 1× | 256 |
| 4 | [spdif](../census/spdif.py) | 234 | FE, D2 | 1× | 256 |
| 5 | [am230x](../census/am230x.py) | 103 | 58, A5 | 4× | 256 |
| 6 | [ir_rc6](../census/ir_rc6.py) | 85 | F8, F5 | 20× | 256 |
| 7 | [qi](../census/qi.py) | 224 | 2C, 46 | 20× | 256 |
| 8 | [rc_encode](../census/rc_encode.py) | 72 | 0D, D6 | 20× | 256 |
| 9 | [pwm](../census/pwm.py) | 68 | 33, CC | 1× | 256 |
| 10 | [ac97](../census/ac97.py) | 236 | BA, 6C | 1× | 256 |
| 11 | [st7735](../census/st7735.py) | 50 | A0, F1 | 1× | 256 |
| 12 | [sda2506](../census/sda2506.py) | 58 | 15, 13 | 1× | 256 |
| 13 | [dali](../census/dali.py) | 64 | F8, 5A | 10× | 256 |
| 14 | [ir_nec](../census/ir_nec.py) | 99 | 0F, DA | 40× | 256 |
| 15 | [microwire](../census/microwire.py) | 63 | 75, E7 | 1× | 256 |
| 16 | [ir_rc5](../census/ir_rc5.py) | 61 | 12, 67 | 25× | 64 |
| 17 | [maple_bus](../census/maple_bus.py) | 354 | 15, 99 | 1× | 256 |
| 18 | [tlc5620](../census/tlc5620.py) | 36 | 21, B5 | 1× | 256 |
| 19 | [rgb_led_ws281x](../census/rgb_led_ws281x.py) | 156 | 97, DB | 1× | 256 |
| 20 | [i2s](../census/i2s.py) | 161 | 96, 63 | 1× | 256 |
| 21 | [swim](../census/swim.py) | 294 | 21, 6F | 1× | 256 |
| 22 | [flexray](../census/flexray.py) | 330 | 51, 90 | 1× | 256 |
| 23 | [usb_power_delivery](../census/usb_power_delivery.py) | 499 | F1, 18 | 1× | 256 |
| 24 | [stepper_motor](../census/stepper_motor.py) | 103 | DC, C9 | 1× | 8 |
| 25 | [em4305](../census/em4305.py) | 339 | 74, 7D | 10× | 256 |
| 26 | [cec](../census/cec.py) | 152 | 78, EF | 40× | 256 |
| 27 | [sdcard_sd](../census/sdcard_sd.py) | 264 | 1E, AC | 1× | 256 |
| 28 | [em4100](../census/em4100.py) | 308 | 17, 90 | 20× | 256 |
| 29 | [tdm_audio](../census/tdm_audio.py) | 117 | 06, E0 | 1× | 256 |
| 30 | [ook](../census/ook.py) | 114 | B6, 64 | 1× | 256 |

## How the peer and checker work

The [fixture](bench.py) loads and reads back the entire image, issues START
once, then clocks in the eight bits MSB first on UIO2 with UIO3 as clock.
The bit period is 400 ns. Both pads are released at 3600 ns. An early
drive or loader change during capture fails the test. The external decoder
sees only the original role channels after release. Some programs reuse
the freed pads for scratch signals and synchronized feedback. One engine
and one fresh boot per value were used. AC97 uses a 12.5 MHz bit clock.
Several roles reproduce both sides of a transaction as a composite waveform.

The [plan](PLAN.md) was recorded locally before grading. The original
35-role draw used drand quicknet round 34596954. DSI, IEC, Miller, Morse
and T55xx were outside its first 30. This trial reused that selection.
The [lock](../../../results/build7/live_data/lock.json) fixed all binaries,
source hashes, grading code, decoder image and exclusions before the second
round. Input round 34607592 was scheduled 60.860 seconds after the local
lock. Both endpoints returned the [same signature](../../../results/build7/live_data/beacon.json).
We verified both BLS signatures for the two rounds and rejected the adjacent
rounds. No private data was submitted. The registration was local, with no
public witness or security boundary between sessions. No redraw or repair
contributed to this score.

**Grading caveat.** During development, the SDA2506 decoder printed CA and
the original checker expected lowercase ca. The [public control](format_control.py)
reproduced this false negative on both chip models. A separate decoder
read the bits as CA. We kept the registered checker unchanged. Its hidden
bytes were 15 and 13 hex, which needed no case conversion. This control
is outside the score.

**Additional model check.** The separate [instruction model](../../../test/build7_reference/model.py)
starts at the first input wait, with the SRAM phase inferred from the testbench
clock. Its post-release transitions matched all 60 measured functional traces.
We then swept all 256 bytes per role in the model. We compared assigned pad
levels and relative transition times from the first edge, ignoring feedback
wires and changes to output enable alone. No two inputs that required different
values produced the same trace. RC5 uses 64 commands and the stepper uses
eight counts. PWM has 61 duty settings and 256 traces because the initial low
interval depends on the calculation. Every duty and period was checked.
These 7680 model cases test variation. Only the 60 hidden cases were graded
by external decoders on the paired chip simulations.

## Recheck

For the later check of the AM230x humidity byte and AC'97 PCM slot, start on `main` and follow [Check the payload fields](../census/README.md#check-the-payload-fields). It uses the same live-byte recordings.

Run these checks from the root of the [tagged checkout](../../../docs/current-release.md#check-the-tagged-checkout) with Python 3.11 or newer.

```sh
python -B -m experiments.build7.live_data.verify
python -B -m experiments.build7.live_data.format_control
python -B -m experiments.build7.live_data.diversity
```

The first command rebuilds each program, replays the [archived records](../../../results/build7/live_data/traces.zip)
and recalculates the [score](../../../results/build7/live_data/report.json).
For each boot the archive holds both images, stimuli, readback logs and
pin captures plus one shared annotation stream. Absolute source prefixes
were removed from simulator logs. The last command recalculates
[model fingerprints](../../../results/build7/live_data/diversity.json).

Add `--decode` to the first two commands to rerun the exact cached sigrok
Docker image with networking disabled. Add `--pairing` to the first command
to require py_ecc and verify the signatures. Both optional steps print
when skipped. A new gate run needs Icarus, py_ecc, the original decoder
image and `B7_PHYSICAL` pointing to the original `Buscraft-physical.zip`.

```sh
python -B -m experiments.build7.live_data.trial --jobs 8 --out /tmp/live-study
```

Use a new output path. The trial reuses the existing locked inputs and
writes a separate report. There is no propagation delay or physical
measurement in the live-byte study.
