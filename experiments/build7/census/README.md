# What could one engine send after the freeze?

**All 30 first submissions passed the stored-message test.** The same 50 MHz circuit also processed new PXX1 inputs after startup and recovered from two I²S framing errors. Start with those two tests to see which work the chip did itself.

- [Task-by-task results](TASKS.md)
- [Registration](PLAN.md)
- [Recorded pins](../../../results/build7/census/)
- [Delay tests](TIMING.md)

| Question | Observation | Scope |
|---|---|---|
| Could it compute a new message? | [One 445-word program](pxx1/FIRMWARE.md) accepted four 16-byte bodies and a repeat. It computed five checksums and inserted up to 26 zeros. All 3,646 pin records matched. | The peer supplied packed bytes and paced the frames. DSView decoded four complete frames and the last through its CRC. [The pin checker](pxx1/CASES.md) rejected altered pulse width, checksum and cadence. |
| Could it detect a fault and continue? | [A 43-word I²S receiver](isolation/README.md) flagged 15- and 17-clock left slots. The next samples were 00FF and A56C. A second engine issued nine identical DAC writes at identical times. | One 16-bit left-channel profile, one uninterrupted fault run and its clean control. |
| Could other programs produce unfamiliar formats? | [30 drawn roles](TASKS.md) used 20–490 words. The 60 selector tests matched on 14,298 pin records per model. All 60 swapped expectations failed. | The two messages could be prepared at assembly. Ten roles used time expansion. AC’97 ran at 12.5 MHz and S/PDIF at a nonstandard 15.625 kHz stereo rate. |

## How blind was the trial?

The [archived GitHub event](beacon.json) records the private registration of commit `f0cd1d2` at 21:55:35 UTC, 91 seconds before [quicknet round 34596954](https://api.drand.sh/v2/beacons/quicknet/rounds/34596954). The same file contains two matching responses from the public beacon. The BLS check accepted the signature and rejected the adjacent round. The [schedule](schedule.json) committed to the SHA-256 of a random test seed before the draw. The [seed](test-key.hex) now makes the payloads reproducible.

I split the 30 assignments into three groups of ten. For each group I gave the [AI tools](../../../README.md#firmware-authors) the [instructions](TASK.md), a programming interface and public test tools. They could inspect the outside decoders, read public specifications and debug their own examples. They were instructed to work in separate folders without reading the project, other submissions or hidden data. This was an internal exercise with no OS sandbox or independent human participant. An organizer smoke test used PWM before the draw. Microwire and I²S were earlier undrawn candidates, and the native SD command differs from the earlier SPI-mode card role.

**Timeline on December 6, 2026 (UTC).** I prepared the task sheet and programming interface locally before the scheduled draw at 21:57:06. My local log puts the starts of sessions A, B and C at 21:57:17, 21:57:25 and 21:57:32. At 21:57:37, I committed the [programming interface](interface.py) and [draw record](beacon.json) to the earlier private repository (`1f8e280`). The [earlier registration](PLAN.md) fixed the task definitions and pass criteria.

I copied and hashed the 30 [first submissions](handins.json) in seven batches before grading each one. The local timestamps below record those saves, to the second. They cannot establish when each author started or finished a program. Only the first 30 entries in [draw order](beacon.json) count toward the score.

| Batch saved (UTC) | 21:58:31 | 21:59:04 | 21:59:38 | 22:00:01 | 22:00:27 | 22:00:38 | 22:02:32 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Submissions | 9 | 3 | 9 | 4 | 1 | 2 | 2 |

**Grading.** Each generator saw two withheld bytes at assembly time. The loader read back every word. A passive pull on pin 3 selected which message to send. The harness made no further changes during capture. I compared all public pin records from RTL and the hosted functional netlist. The [external decoder](external/README.md) received the resolved levels and timestamps. I wrote some format-specific checks in the [original grader](https://github.com/stephenebert/buscraft-jane-street-asic/blob/buscraft-review-50mhz-r2/experiments/build7/census/grade.py) after seeing the decoder annotations. To test those checks, I swapped the expected answers for each pair of recordings. The grader rejected all 60 mismatches. No firmware repairs or replacements entered the score.

## What counts as one entry?

The [inventory](external/inventory.md) starts with 60 direct-input decoders. It excludes seven measuring tools and four buses outside the eight-pad screen. The remaining **49 entries** include line codes, device commands, composite exchanges and several related formats. An example may represent both ends of a conversation. This count measures catalog coverage. It says nothing about complete stacks, electrical compliance or maximum operating rates.

| Group | Entries | Separate observation |
|---|---:|---|
| Draw | 30 | 20 used unscaled time. Ten used the registered multipliers. |
| Undrawn | 5 | All ten choices matched on 7,037 pin records per model. Three roles used expanded time. |
| Prior work | 10 | Eight established roles plus SWD and 1-Wire with prior modeling. All 20 choices matched on 1,064 records per model. Wiegand used expanded time. |
| [Wider roles](wide/README.md) | 3 | AUD, LPC and seven-segment used two engines. Each produced two values in order and rejected reversed expectations. |
| [DCF77](dcf77.py) | 1 | A 100,000× expansion placed the recorded pulses on a minute scale. Both preset times decoded with all three even-parity checks. No real-time stability test. |

The hidden low-speed USB packets required no stuffing. Two [additional packets](../../../results/build7/census/stuff/) with FF and 7F required two and one inserted bits respectively. Their independent decodes included the expected stuffing and CRC. For EM4305 the checker verifies both the LSB-first byte and a mirrored copy used by the decoder. For the stepper role it checks the final direction on the pins because the decoder reports each step at the next edge. Unknown device names in infrared lookups do not indicate framing errors.

## Check the payload fields

The original grader could accept the requested byte from the AM230x temperature field or from an inactive AC'97 slot. I rechecked all eight recordings from the prepared-message and [live-byte studies](../live_data/README.md). Each requested byte was in the AM230x humidity-low field or in AC'97 PCM slot 3 of both frames. The stricter grader rejected all 255 other byte values for each recording.

Run this later check from the root of the `main` checkout with Python 3.11 or newer. It uses the saved sigrok annotations and checks that the RTL and gate pin histories match. Add `--decode` with the [registered sigrok image](external/README.md#reproduce-from-the-repository-root) installed to decode all eight recordings again and try two altered waveforms. One moves the AM230x byte into the temperature field while preserving its checksum. The other moves the AC'97 sample into inactive slot 4 for just the first frame.

~~~sh
python3 -B -m experiments.build7.census.field_replay
~~~

## Reproduce

Run these checks with Python 3.11 or later from the root of the [tagged checkout](../../../docs/current-release.md#check-the-tagged-checkout). The default check reassembles the programs, compares the functional model recordings, checks saved decoder annotations, replays the local pin checks and verifies the timing receipts. It uses the standard library. The optional pairing check uses py-ecc 8. The `--decode` option reruns the catalog decoders in the [pinned Docker image](external/README.md). For PXX1, the verifier prints `SKIP` for each runtime it did not execute. To rerun the DSView Python adapter and sigrok-cli, follow [these instructions](pxx1/CASES.md) with the [gate recording](../../../results/build7/census/pxx1/gates/pins.csv).

~~~sh
python3 -B -m experiments.build7.census.verify
python3 -B -m experiments.build7.census.verify --pairing --decode
~~~

To generate new traces, point B7_PHYSICAL at the [physical ZIP](../../../docs/current-release.md) and put Icarus Verilog on PATH. Use fresh output directories. The first command runs all 35 registered roles in draw order. The second runs the ten returning roles. The last two cover PXX1, USB stuffing and the accelerated DCF77 minute. [I²S recovery](isolation/README.md), [wide examples](wide/README.md) and [propagation delays](TIMING.md) have separate replay commands.

~~~sh
python3 -B -m experiments.build7.census.run --out build/catalogue
python3 -B -m experiments.build7.census.run --out build/returning swd onewire_link can i2c jtag mdio ps2 spi uart wiegand
python3 -B -m experiments.build7.census.pxx1.run --out build/pxx1 --series --gates
python3 -B -m experiments.build7.census.supplement build/extra
~~~
