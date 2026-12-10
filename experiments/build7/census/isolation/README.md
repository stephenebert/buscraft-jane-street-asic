# I²S framing recovery during TLC5620 writes

In one uninterrupted session, the receiver rejected a short and a long left
slot and returned the next sample correctly each time. All nine concurrent
DAC writes matched the clean control down to every edge. This supplement
is outside the catalogue score. See the [scope and criteria](PLAN.md) and
[recorded results](evidence/result.json).

| Frame | Left / right input (hex) | Clean echo | Injected WS low (SCK periods) | Injected run |
|---|---|---|---:|---|
| 1 | 93e5 / 1234 | 93e5 | 16 | 93e5 |
| 2 | 4001 / 9abc | 4001 | 15 | error at 32.49 µs |
| 3 | 00ff / 8001 | 00ff | 16 | 00ff |
| 4 | f3a8 / 00ff | f3a8 | 17 | error at 74.09 µs |
| 5 | a56c / fe11 | a56c | 16 | a56c |

Each 113.6 µs capture starts after the public loader reads back all 73 words
and starts each engine once. The peer drives only SCK, WS and SD (pads 0–2).
At 1.5625 MHz SCK, the 43-word receiver checks the left slot and re-arms
at the next right-to-left WS transition. On pad 3, an error raises a 160 ns
pulse 90 ns after the decisive rising clock. A valid sample raises a 320 ns
pulse after 110 ns, then a low 80 ns spacer and 16 MSB-first 80 ns data cells.
The timings reflect one simulation phase. The receiver ignores right data
and can wait indefinitely for a missing clock. Width errors refer to this
16-bit profile. Other I²S profiles allow different word lengths.

The 30-word loop reuses the [DAC transmitter](../tlc5620.py) on pads 4–7
(CLK, DATA, LOAD, LDAC). Each falling LOAD captured command 0x296 (DAC B,
1×, code 0x96), with 11 falling CLK edges at 1 MHz and 12.54 µs between
commands. All 271 DAC records, including initial state, matched across runs.
The full RTL and gate CSVs were byte-identical per condition (637 clean and
625 fault rows). The [pin checker](decoder.py) rejected seven trace mutations
across the two conditions, including a missing error and an altered recovery
sample. These are digital functional simulations at 50 MHz without SDF.

## Reproduce from the repository root

From the root of [`buscraft-review-50mhz-r2`](../../../../docs/current-release.md#check-the-tagged-checkout), use Python 3.11 or later to recheck the saved pin histories, firmware images, peer stimuli and receipt. To resimulate, also install Icarus Verilog, set `B7_PHYSICAL`
to the [frozen](../../blind/freeze.json) `Buscraft-physical.zip` and choose
an unused output directory. The runner verifies the archive and source hashes.

```sh
python3 -B -m experiments.build7.census.isolation.run experiments/build7/census/isolation/evidence --verify-only
python3 -B -m experiments.build7.census.isolation.run build/isolation
cmp experiments/build7/census/isolation/evidence/result.json build/isolation/result.json
```
