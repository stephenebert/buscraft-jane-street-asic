# Check a candidate EEPROM retry change

This tool answers a practical, bounded question: does a change to the supported
AT24 helpers still read back a write when programming takes time and a requested
sleep wakes late? It accepts a local C file, runs its extracted helpers through
the public pins of the programmable ASIC RTL, and returns a regression verdict.

The historical [Zephyr repair](https://github.com/zephyrproject-rtos/zephyr/commit/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83)
explains the concrete failure: sleeping or preemption can carry a retry loop past
its timeout before another I2C attempt. An instant-ready mock hides that problem.
This is a known, repaired upstream defect, not a new bug discovery.

## Contract fixed before candidate runs

All four conditions perform the same write of `0xCA` at offset 3, then a one-byte
random read at I2C address `0x50`. Timeout is 4 ms. The modeled programming
duration is 2 ms; a requested sleep is 1 ms. All results must fit the existing
262,144-clock watchdog budget at 20 MHz (about 13.1 ms), and finish with pins
released and no protocol or core error.

| Condition | Device interpretation | Actual sleep | Required behavior |
|---|---|---|---|
| `instant_ready` | Write visible immediately | 5 ms if requested | Read succeeds and returns `0xCA` |
| `normal_wakeup` | Busy for 2 ms after write STOP | 1 ms | Read succeeds and returns `0xCA` |
| `delayed_wakeup` | Busy for 2 ms after write STOP | 5 ms | Read succeeds and returns `0xCA` |
| `permanently_busy` | Never ready after write STOP | 5 ms | Read reports I/O failure; it must not invent success |

The contract does not demand the upstream fix's exact number of retries. A
different supported helper implementation can pass if its actual traffic and
return value satisfy these conditions within the budget. Independent decoding
of saved pin transitions must support the native driver's reported outcome.
An incomplete execution or invalid trace is an error, never a passing result.

Both host models initially consume the same traffic. At the first ACK/NACK
disagreement the fixture records the stopped transaction and selects the model
specified by the condition. This choice is scripted. The recorded disagreement
explains which assumption the instant-ready mock omits; it is not required for
success if a candidate waits until the device is ready before attempting a read.

## Run your edit

Requirements: Python 3, local Docker, and the Linux ARM64 reviewer runtime.
Create the runtime once if it is not already cached:

```sh
docker build --platform linux/arm64 -t protocol-at24-runtime \
  -f demo/reviewer/Dockerfile demo/reviewer
```

The build downloads pinned tools and upstream sources. The candidate execution
has network access disabled. It uses the local Docker Unix socket, not SSH.

Export a working copy of the fixed source from that runtime without networking:

```sh
mkdir -p build/at24-edit
docker run --rm --network none --read-only --entrypoint cat protocol-at24-runtime \
  /opt/reviewer/eeprom-sources/fixed/eeprom_at2x.c > build/at24-edit/eeprom_at2x.c
```

Use a new destination for each working copy so the export does not overwrite
your edits. Edit that file and pass it as `--candidate` below.

Start from the fixed `drivers/eeprom/eeprom_at2x.c` at commit
`62a13fb03b84ab618e6f2a26e36b90d2fcddfb83`, or its pinned parent
`41279af8a416e45b26a08550a3fe882d4aabba5a`. The existing reviewer evidence also
retains these complete files under `result/eeprom/drivers/{fixed,old}/`.
Keep the original file and modify only these helpers in a separate candidate:

- `eeprom_at2x_limit_write_count`
- `eeprom_at24_write`
- `eeprom_at24_read`

Then run from the repository root:

```sh
python3 tools/check_at24_candidate.py \
  --candidate /absolute/path/to/eeprom_at2x.c \
  --output build/my-at24-check --image protocol-at24-runtime
```

Use a fresh output directory each time. On the development laptop, omitting
`--image` uses its recorded cached reviewer image. The tool never pulls an image
implicitly. `--driver-source-dir` optionally supplies the same hash-verified
offline old/fixed sources and Apache license used by the historical runner.

The command returns:

- `0`: all four conditions passed.
- `1`: an observed behavioral regression; inspect `result/summary.md`.
- `2`: unsupported input, compilation/runtime failure, or invalid evidence.

`result/report.json` contains each verdict, native returns, the first model
disagreement, and independently decoded wire traffic. `result/traces/` preserves
raw observations and the driver's requests/replies. `result/drivers/` preserves
the full candidate, exact compiled helper excerpts, license, compiler output and
binary. Hashes bind the source and executable to this run; hashes are not a
security signature. The source snapshot and container receipts remain beside
the result. Existing experiments and prior candidate runs are never overwritten.

If the instant-ready and normal-wakeup cases pass but delayed-wakeup fails,
inspect the native sleep and timeout decisions after the first busy NACK. The
documented upstream repair makes another I2C attempt before abandoning the
operation. Keep the permanently-busy condition when repairing the loop: merely
returning success or retrying without a bound is not an acceptable fix.

## Limits and acceptance of the tool

Only the three helper bodies are compiled with the existing native shim.
Unchanged surrounding source must match a verified pinned version; edits to
other functions, macros, includes, layouts or configuration are rejected rather
than silently ignored. Helper signatures, supported API calls, one-byte transfer
shape, and 1 ms sleep requests must remain compatible with the fixture.

This is not a full Zephyr application, target CPU, real kernel scheduler, complete
EEPROM emulator or physical chip test. It does not establish broad driver
correctness, hardware interoperability or superiority to a capable emulator.
Candidate files are executable code and should be code the developer trusts;
the local container is a reproducible runtime, not a hostile-code sandbox.

Before calling this tool demonstrated, test separate external files containing
the unchanged upstream fix, the old helper, and a fixed-source file whose read
retry policy is reverted. The fixed source must pass, and both defective inputs
must fail delayed wake-up while their ordinary cases remain visible. Also check
that a helper which reports success after a NACK fails the busy-device control.
Keep unfavorable results. Stop when this bounded developer task is reproducible;
do not run another diagnostic pilot to seek a comparative advantage.

## Demonstration result: October 2, 2026

Four supplied files were compiled as `candidate` and each ran all four conditions
in a fresh offline container. Verdicts use observed behavior rather than the
file's name or whether it matches a historical version:

| Supplied file | Instant ready | Normal wake-up | Delayed wake-up | Permanently busy | Exit |
|---|---|---|---|---|---:|
| Unchanged upstream fix | Pass | Pass | Pass | Pass: returns error | 0 |
| Unchanged old source | Pass | Pass | **Reject: misses retry** | Pass: returns error | 1 |
| Fixed file with read helper reverted | Pass | Pass | **Reject: misses retry** | Pass: returns error | 1 |
| Fixed helper with final `return err` changed to `return 0` | Pass | Pass | Pass | **Reject: unsupported success** | 1 |

The delayed-wakeup condition produces one read attempt and `-5` for the old and
reverted helpers, versus two attempts and `0xCA` for the fixed helper. The
false-success candidate returns success even though both decoded read attempts
receive NACK, and the checker rejects that contradiction.

Evidence is recorded in [the completion receipt](../../../results/at24_candidate_regression.json).
The raw runs remain under `build/at24-candidate-preflight-20261002/`.
Initial attempts are also retained: they returned error because the recorder
wrote integer status bits while the contract required booleans. The recorder
was corrected, and the four `*-v2` runs above were newly executed; earlier
results were not relabeled. No ASIC RTL, original driver harness, device model,
historical experiment or prior comparison result changed.

The earlier report-only and live debugging comparisons both tied. Their results
remain unchanged. This tool supplies a reusable regression workflow, not new
evidence that the breakpoint improves diagnosis or a prediction of an award.
