# Public controls for the three receive-and-report fixtures

These controls check what the external peer sends, and whether the judge recognizes a manufactured diagnostic reply. The three profiles are AM230x humidity data, the DCF77 minute and the RC-6 mode 0 command. There are no firmware hand-ins or hidden-case values in this pack.

## Run the controls

Use a checkout containing the three sealed profiles, Python 3.10 or newer, and a running Docker daemon with the registered ARM64 sigrok image. The control script checks the profile and decoder source hashes first. Set `repo` to that checkout and run the command below from the directory containing this file.

```sh
repo=/path/to/private-checkout
python3 controls.py --repo "$repo" --out public-controls.json
```

The registered decoder image has the local tag `protocol-independent-i2c:4dccfc19c9eb16be` and ID `sha256:f9a63ea706ae7e3993d733a1b2642e48b3371cbe80f1da82596a267955a5f496`. Its Dockerfile is `experiments/independent_i2c_decoder/Dockerfile`. Docker runs the decoder offline with no workspace mounted. A missing or different image fails the command. The three sealed profiles are at commit `7bddca48de1665d79f5253be5f449dd731087ddd`. A later checkout works if the listed files still match. Compare the result with `results.json`.

## What was checked

| Check | Observed result |
| --- | --- |
| Earlier transmitter recordings | All 12 traces matched a waveform built from the task description, edge for edge after aligning the first protocol edge. Each of the three roles had two older application values, recorded on both RTL and routed gates. |
| Public incoming cases | All 12 request traces matched the separate waveform implementation. There were three complete inputs and one deliberate fault per role. |
| External decoding | Unmodified sigrok decoded all nine complete fields. AM230x and RC-6 produced no complete annotation for their truncated inputs. DCF77 produced 79 annotations and failed its minute-parity check. The wire comparison confirmed the other calendar fields and the closing marker. |
| Manufactured answers | All nine correct diagnostic replies were accepted. For each role, the grader rejected a changed expected reply, all responses removed, a different complete input with the original claimed output, and a good request inserted in the malformed slot. |

The older recordings begin with passive simulation pull levels. Alignment starts from the transmitter's driven idle and compares every subsequent transition, including its polarity and timing relative to the first protocol edge. Historical DCF77 recordings end after the final data bit. The registered receiver test adds the next pulse after the missing second 59, and the control checks that additional closing edge. AM230x uses the tightened five-byte semantic checker from the sealed checkout. Its historical transmitter, the RC-6 and DCF77 transmitters, and their instruction interpreter match the frozen RTL release's source.

The chip sees four-times accelerated AM230x input, twenty-times accelerated RC-6, and a DCF77 nominal second every 10 µs. Scaling the decoder timeline restores the nominal protocol timing for interpretation. Each trial varies the byte and initial idle phase at fixed line timings. These checks establish the specified peer and grader behavior on public vectors. The trial score comes from separate recordings produced by the submitted receiver firmware.
