# Production board adapters against actual RTL

The main adapter migration passed nine public RTL cases under CPython and the
cached Unix MicroPython v1.26.1 runtime with a 128 KiB heap. The same full adapter
client runs in both runtimes. Two additional controls pass on each older circuit:
the frozen `39baefd6d366a2acd9d109141b951e8599530738` revision and the prior
byte-operation `9c9ca33e41893ab51810c647d0118c54be37b3cf` revision. Diagnostic mode
refuses them before STOP/CLEAR/program writes, while explicit ACK-only mode loads
and starts the output smoke test.

The actual `Loader` and `ContinuousLoader` constructors and methods execute
through an SDK-shaped facade. Every ASIC response comes from the public ports
of the corresponding RTL; the test does not fabricate ACK, identity or readback.

The nine candidate cases cover:

- Manual verified upload and explicit START on both engines, with 3 and 128 words.
- PAUSE readback rejection and CLEAR invalidation of START authorization.
- A corrupted loader data nibble, no START, continued peer drive and explicit close.
- Lost Pico pin ownership, driver release and no unsolicited global reset.
- Continuous reset/PWM handover, verified ARM, observed event and FINISH at 20 MHz.
- Corrupted peer upload under PWM, with no peer START.
- Explicit 40 MHz contract: missing ARM contract rejected before START; matching
  contract accepted, event observed and FINISH releases outputs.

The complete CPython/MicroPython candidate runs each issue six explicit STARTs,
311 program-write/CLEAR commands and two intentional corruptions. The test
compares their case inventories and command counts. Final MicroPython post-GC
free heap was 66,048 bytes before the workload and 65,312 afterward. These are
not peak-allocation or installed-board SDK memory measurements.

The surrounding controller/Linux host regression passed **138 tests**, including
12 new diagnostic policy tests. They exercise identity and readback receipt
validation before Linux ARM, missing/malformed fields, no fallback, invalid
configuration before I/O, stale authorization, failures, serial interruptions,
reset failure behavior, and clock/pin ownership. These unit transcripts are
separate from the actual RTL cases.

## Retained evidence

[integration_receipt.json](integration_receipt.json) binds the production adapter
and RTL hashes, final RTL report, unit report and the complete raw archive.
The final runner report, `evidence/attempt-04.json`, remains in the
engineering workspace. The local raw archive is
`build/identity-adapter-evidence-01.tar.gz`; it contains all four attempts,
source snapshots, compiled simulations, public pin CSVs, RPC traces, failure
stderr and unit logs. The release supplement retains this archive.

Attempts 01 and 03 failed in the test facade, not production code. Attempt 01
used `__dict__.update`, unsupported by this MicroPython runtime; the facade now
uses `setattr`. Attempt 03 expanded coverage to frozen hardware and 40 MHz but
assumed a particular dictionary iteration order when checking an error string.
MicroPython correctly rejected the absent clock contract and named a different
missing field. The check now matches the common contract-error prefix. Both
failed attempts remain in the raw archive; attempt 02 passed the initial cases.
Production adapter bytes were unchanged across these test-facade repairs.

## Reproduction

From the repository root, with the same cached Icarus executables and offline
MicroPython container image recorded by the runner:

```sh
python3 -B experiments/identity_adapters/run.py \
  --runtime /absolute/path/to/pinned/linux/micropython \
  --output build/identity-adapters-new
```

The output must not exist. `iverilog`, `vvp` and `docker` are found on `PATH`;
`--iverilog`, `--vvp` and `--docker` select explicit executables. Source ZIPs
use separately retained, hash-pinned old RTL for the refusal controls. The runner snapshots/hashes inputs and verifies they
remain unchanged. `--skip-micropython` runs CPython and both older-RTL controls
only; such a run makes no MicroPython claim. No tools are downloaded or rebuilt.
The raw archive's unit report records the complete unit-test command.

## Scope

This is functional simulation and portable-runtime evidence. The facade models
SDK properties, pin direction and clock ownership; it is not an execution of
SDK internals or a real RP2040/RP2350 board. It advances simulated clocks at
requested waits and does not reproduce host wall-clock delays or physical PWM.
There is no new SDF, physical clock, voltage, wiring, USB latency or silicon
claim. The qualified RTL itself is unchanged. Board/shuttle identity and
physical electrical checks remain in the deployment contract.

See [the production API guide](../../demo/asic-bringup/ADAPTER-MIGRATION.md) for
mode selection, current examples, compatible frozen hardware and cleanup.
