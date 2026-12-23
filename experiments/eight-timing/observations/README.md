# Did all eight programs answer in time?

Yes. Each program passed its original profile at the fast, typical and slow corners of the routed Build 7 model. Each simulated chip ran one program. The five native programs drove the bus on engine 0. The three receivers sent a diagnostic UART report on engine 3.

The third DALI query went to a different address. All three runs returned `CF`, then `C4`, stayed silent for that query and returned `9C` on the next one. Each run reached the end of the 13,687,677-cycle input, including the quiet interval after the last reply. All 144 output-enable changes fell inside their predicted windows. The [original 7 of 8 score](../../../docs/receive-eight-replay.md) still stands. That trial gave the simulator 30 minutes per program. Here I timed the replies on the simulated wires.

## What I knew before the draw

GitHub recorded [the predictions](https://github.com/stephenebert/buscraft-jane-street-asic/commit/553b47f378776c1ff4546e6d78419ec1e03d54c3) at 13:30:27 UTC on 22 December 2026. Quicknet round 35047661 was scheduled for 13:32:27 UTC. The [signed draw](draw.json) picked a schedule from 64 candidates and a phase from 4,096 possibilities per program. The programs, engine choices, predictions and [scoring rules](../README.md) were already fixed. DALI used case 38 with a total input delay of 20,497 ps.

## What the reader saw

Each entry is the longest simulated delay in ns for the [primary event](../static/README.md), including 10 ns in each direction. The final two columns show the precomputed slow-corner upper bound and the profile deadline. Each run was checked against its own corner.

| Event | Fast | Typical | Slow | Slow bound | Deadline |
|---|---:|---:|---:|---:|---:|
| SWD driven bit change | 70.454 | 71.452 | 73.298 | 86.237 | 920 |
| Microwire data change | 95.036 | 96.844 | 99.918 | 129.200 | 400 |
| 1-Wire zero pull-down | 7,112.888 | 7,113.956 | 7,115.902 | 7,126.788 | 14,000 |
| DALI first pull-down | 4,162,351.757 | 4,162,352.825 | 4,162,354.771 | 4,162,386.788 | 9,166,520 |
| T55xx first high | 704,570.881 | 704,571.879 | 704,573.674 | 712,346.237 | 2,048,000 |
| AM230x report start | 314.460 | 315.990 | 318.527 | 349.337 | 165,920 |
| DCF77 report start | 2,592.946 | 2,594.476 | 2,597.013 | 2,649.337 | 36,920 |
| RC-6 report start | 433.131 | 434.661 | 437.198 | 449.337 | 367,480 |

All 1,548 measured intervals met their conditional upper bounds. The draw exercised 16 of the 17 event types. The Microwire dummy-data latch was already low, so there was no data change to time. The enable and sampling checks still applied.

The [edge table](edges.csv) compares each predicted change of raw data or output enable with the recording, including data changes while disabled. Of 2,556 changes, 2,265 landed at the nominal time and 291 arrived 10 ps early. None was outside its route window. All 24 runs passed the readback, clock-wire, status and bus ownership checks. For each run I changed the expected answer, then tried a trace with all replies removed. The checker rejected both.

## Why there are extra DALI recordings

Three interruptions ended the jobs before the recorder finished. I kept the same inputs, engine and phase each time. The first saved 48, 48 and 44 output changes at fast, typical and slow. The second stopped before recording pins. The third saved 32, 31 and 32 changes. I kept the [interrupted recordings](interrupted.zip) separately. I restarted all three corners from cycle zero with the same draw in a separate Terminal session. Every saved partial pin trace matched the start of its completed trace byte for byte. Only complete runs count. The other 21 scores were unchanged.

## Replay the checks

Start at the root of a full clone with Python 3.11 or later. The original programs are on the [trial branch](https://github.com/stephenebert/buscraft-jane-street-asic/tree/538e86d8076953efbfbc3d8b3f10745e677612b7/experiments/build7/receive_eight). For the signature check use an environment with py-ecc 8.0.0 installed. Omit `--beacon` to regrade the recordings without checking the signature. The verifier checks the [recordings](records.zip), the retry inputs and trace prefixes, the [scores](scores.json) and the edge table. Both checks run offline without a simulator.

~~~sh
WORK=$(mktemp -d)
git archive 538e86d8076953efbfbc3d8b3f10745e677612b7 | tar -x -C "$WORK"
python3 -B experiments/eight-timing/observations/verify.py --archive "$WORK" --beacon
~~~

The saved logs omit temporary directory names from SDF warnings. The receipts retain the original hashes. [These hashes](log-hashes.json) cover the logs as stored.

This is a propagation-delay simulation with behavioral SRAM. The model omits five macro timing sections and Icarus skips 3,044 timing-check sections per view. The nominal forecast shares delay arcs with the simulator. The separate route windows use OpenSTA. I did not run the optional external sigrok input audit. The input edges stayed away from the sampling aperture. Even the closest bound, 227.239 ns for Microwire’s dummy enable, left 172.761 ns before the 400 ns deadline. There was no missed deadline to predict. I have no physical pin measurements.
