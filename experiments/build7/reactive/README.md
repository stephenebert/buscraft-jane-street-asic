# Live requests after assembly

Can a program reply to data its author never saw? The controller supplied the bytes over the pins. I started one fresh [coding session](../../../README.md#firmware-authors) per role. Each wrote one engine image and tried a public example. **All three first submissions passed both new sessions on RTL and the hosted functional netlist.** No image was revised after hand-in.

| Drawn role | Words / 512 | What changed on the wire | Compared samples per model |
|---|---:|---|---:|
| [I²C](i2c.py), 400 kHz | 69 | Write two bytes, read their CRC-8. The first pair changed from `0B AA` to `AC 23`. The first reply changed from `C8` to `0D`. | [936](../../../results/build7/reactive/i2c/result.json) |
| [Native SD CMD8](sdcard_sd.py), 250 kHz | 134 | Echo the check byte and compute the R7 checksum. Answer 16 valid requests and leave CMD released on four with bad CRC. | [2,160](../../../results/build7/reactive/sdcard_sd/result.json) |
| [MDIO](mdio.py), 500 kHz | 144 | Remember two writable 16-bit registers, read register 17 and compute their XOR. Ignore traffic to a second PHY. | [2,990](../../../results/build7/reactive/mdio/result.json) |

A sample is one scheduled rising edge, including incoming bits and turnaround. A pin record instead logs a change or boundary. Each pair of models produced identical pin records. The scorer rejected a change at the first, middle and last driven sample in each of 12 captures (36 negative controls). These are functional simulations without propagation delays.

## What was fixed when?

Both registrations use the archived UTC branch-creation time on December 7, 2026. Each round is the first quicknet round scheduled at least 60 seconds later.

| Archived GitHub registration | Signed public round | Use |
|---|---|---|
| [03:09:59, rules and grader](draw.json) (`83f7d21`) | [34603232 at 03:11:00](https://api.drand.sh/v2/beacons/quicknet/rounds/34603232) | Draw three of four roles. SWD was left out. |
| [03:13:03, first submissions](inputs.json) (`287ac16`) | [34603293 at 03:14:03](https://api.drand.sh/v2/beacons/quicknet/rounds/34603293) | Generate two sessions per role using the same image. |

I prepared all four tasks, the examples and the grading rules before the first draw. The 123 seconds from role selection to registration cover all three submissions. Each session could retry its assigned example with [the local test script](TASK.md) before handing in its program. I did not measure individual coding times.

The [plan](PLAN.md) records the filter and its seven exclusions, [author brief](TASK.md), peer and grader. The roles use familiar interfaces. I chose the tasks. Each author had an example generated with seed `b'example'`, the production assembler, instruction reference and a compiled RTL fixture. Session separation relied on instructions and separate working directories on one machine. The beacon signatures authenticate the randomness. The GitHub activity records were private at the time of the draw, so a third party could not independently witness the registration then.

Only the input bytes and start phase came from the second beacon. The frame format, error positions and operation order were fixed. MDIO reads register 17 and the XOR in the draw. SD uses one particular CRC bit for its negative cases. The registered grader checks ownership and stability around sample points. It can miss a pulse between windows or a malformed repeated START. The [supplement](supplement.md) examines these gaps and runs different sequences separately with the locked images. None of these tests establishes full protocol compliance.

The authors saw the [original instruction manual](isa-at-draw.md.txt). The [current manual](../../../docs/isa.md#loading-a-program) clarifies that STOP copies the active route into the shadow register and discards pending edits. The replay checks the original manual against its registered SHA-256. The commit check verifies that copy at the historical path `docs/isa.md` in both registrations. For `run.py`, it reverses the one edit that redirects the manual lookup and checks the resulting bytes against the hand-in.

I registered the plan and firmware in the private repository `stephenebert/buscraft-submission` before the first commit in this repository (`0412b55`). The [offline proof](registration-proof.json) stores the two original commit records and the directory entries along the registered files’ paths. The verifier recomputes Git SHA-1 object IDs for each commit, tree and checked file, and confirms that the hand-in commit names the plan commit as its direct parent. The second beacon record was collected after hand-in. Its signature authenticates the round, while its registration time comes from the archived GitHub event.

## Replay from the repository root

Run these commands from the [tagged checkout](../../../docs/current-release.md#check-the-tagged-checkout) with Python 3.11 or newer. The first two commands use saved traces. The third checks the original registrations offline and works from a source archive or shallow clone.

~~~sh
python3 -B -m experiments.build7.reactive.run
python3 -B -m experiments.build7.reactive.supplement
python3 -B -m experiments.build7.reactive.commits
~~~

For BLS signature checks and adjacent-round negative controls, install py-ecc 8 in an isolated environment and add `--pairing` to the first command. Without it, the verifier checks agreement and derivation and prints SKIP for authentication.

For new captures use Icarus Verilog and the release’s physical archive. Choose a fresh output directory. Compare the three generated result.json files to the [saved results](../../../results/build7/reactive/). The saved simulation logs omit the absolute checkout path.

~~~sh
python3 -B -m experiments.build7.reactive.run --simulate build/live-requests --physical Buscraft-physical.zip
~~~
