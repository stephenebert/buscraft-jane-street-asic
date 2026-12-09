# Upload and arming latency

This fixture profiles the deployed Python controller against the unchanged
20 MHz RTL. It separates three quantities:

- **Modeled time:** explicit controller waits plus an assumed cost per board API call.
- **Protocol work:** accepted frames, commands, uploaded words and route readbacks.
- **Wall time:** the interpreter, socket facade, simulator and host operating system together.

Wall time is not a measurement of MicroPython on an RP2350, the Tiny Tapeout
SDK, GPIO, USB or a physical Linux host. The sensitivity settings are assumptions,
not measured board timings. There are no SDF delays or physical measurements.

The predeclared decision rule and limits are in
[the experiment plan](../../docs/controller-latency-plan.md). Its original 10%
cold-operation criterion is preserved, but subsequent review found it unreachable
for wait-only changes with other work fixed in this grid. The
[study](../../docs/archive/notes/controller-latency-study.md) now separates absolute requested-wait
savings, upload and after-startup improvements from the diluted cold percentage.
The released default remains unchanged because physical benefit and application
need are unestablished, not because this criterion rules out every useful speedup.

## What runs

The full run uploads 1, 16, 53, 64 and 128 words. The 1-, 16- and 128-word
images are upload-only length probes. The 53-word image is the actual MAX31855
room-temperature program, but this study does not execute its SPI application.
The actual 64-word MCP watchdog program is armed, receives the specified I2C
input vector and produces an observed P2 event. This vector is not Linux.

The second engine starts a repeating `BC` UART before every target upload.
An independent audit decodes its bytes and stable bit interiors from output
edges. It checks the accepted upload commands and route readbacks, running/P2-low
state at arm, and a P2 rise between the selected input fall and the next input
transition. No instruction-memory readback is claimed.

The baseline executes `ContinuousLoader` directly. The candidate is an isolated
subclass in `client.py` that lowers the continuous wait floor from 2 to 1 µs.
It retains the same ownership checks and transport. No deployed controller or
hardware source is changed.

Before a new run, `candidate_guard.py` checks that the candidate differs from the
reviewed deployed method only in its wait floor, and that `ShorterWait` is the
candidate module's only top-level class. It fails before simulation if either
method or that class inventory has otherwise changed. It does not validate
arbitrary module behavior. A legitimate `_advance` refactor still requires
reviewing the comparison again; do not simply update the pinned method to
silence the guard. This guard was added after the recorded study; it does not
rewrite the captured execution sources.

## Run locally

Use the existing [MicroPython controller runtime setup](../micropython_controller/README.md)
for Icarus, cocotb and MicroPython v1.26.1. The recorded container image is
`sha256:98961383f16613376b697650e444095510b8b00dfe95179e8ab6a314991ebe8b`.
The recorded Linux MicroPython binary SHA-256 is
`289fea435e23c025598b4983ea19d2962a0cdab916d853b8ddeb1cf0c03dd9d8`.
These are existing local dependencies; the profiling run does not rebuild them.
A separately rebuilt VM needs its provenance reviewed before changing the
auditor's pinned runtime identity.

With the repository mounted at `/work`, run inside that container:

```sh
python -m experiments.controller_latency.run \
  --output /work/build/controller-latency-new \
  --runtime /absolute/path/to/micropython --heap 128K \
  --api-cost-ns 250 --wait-floor-us 2 --initial-phase-ns 0
python -m experiments.controller_latency.audit /work/build/controller-latency-new
```

Use a new output directory each time. Set `--runtime /usr/local/bin/python
--heap native` for the CPython comparison. Set `--wait-floor-us 1` for the
isolated candidate. `--mcp-only` runs the complete 64-word workflow without the
four upload-only probes.

The sensitivity grid uses API costs of 50, 250 and 1,000 ns, both wait floors,
and phase settings 0 and 25 ns. The fixture first acts at `1 + phase` ns, so
the actual first-action phases are 1 and 26 ns. These two half-cycle positions
are a bounded check, not an exhaustive asynchronous timing study.
Optional `--host-wait-us 1000` or `10000` inserts an explicit delay between
upload and arm; default zero avoids assuming an unmeasured USB delay.

The runner copies its sources, unchanged RTL, program generators, payload,
runtime identity and test result into the output directory. The auditor binds
those captured hashes and reconstructs latency from every recorded API operation.
Markers and final report transmission consume no modeled board time. Published
results should record the auditor hash as well as the execution source hashes.
Early recorded runs bind the predeclared plan through the separate `before.json`
receipt; the current runner also copies the plan into each source snapshot.

To verify that damaged evidence is rejected:

```sh
python -m experiments.controller_latency.negative \
  /work/build/controller-latency-new \
  --output /work/build/controller-latency-negative-new
```

This copies evidence before changing an accepted command nibble, a recorded
wait duration and a UART edge. Each copy must fail; the original must pass
before and after. The auditor also refuses Python's assertion-disabled `-O` mode.

The recorded study has an aggregate checker that rereads its runs and controls:

```sh
python3 -m experiments.controller_latency.summarize \
  build/controller-latency-20261018-01 \
  --output results/controller_latency_20261018.json
```
