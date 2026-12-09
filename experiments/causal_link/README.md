# GPIO cut and replay verification experiment

This is a bounded causal-intervention check of an existing RTL/peripheral/native
driver demonstration. It tests whether the peripheral observes the intended GPIO
connection. It is an application of established causal and directed fault-injection
testing, not a claim to have invented either method.

Read the [frozen plan](plan.json) and [review](../../docs/archive/notes/causal-link-review.md).
The run uses unchanged production RTL and the retained autonomous MCP23017
fixture. The late-event program is 57 words; the no-event and early-event
controls are 4 and 5 words. This does not replace the newer 61-word reviewer
application or its saved evidence.

## What changes between runs

- **Live:** connect the actual ASIC GPIO output to the modeled peripheral.
- **Cut:** disconnect that path and hold the recipient low. Continue recording
  the actual ASIC output and retain source-side input feedback.
- **Replay:** drive the disconnected recipient from the corresponding correct
  live recording, aligned to GPIO arming time. Bind the source case and waveform
  by hash; do not generate the replay from an expected result.

The cut is an ideal digital disconnection, not a short to a driven output.
The deliberately faulty adapter bypasses the recipient and supplies the peer
directly from the source. This is a seeded simulation fault, not a production
defect. Source and recipient coincide in live runs; the cut discriminates them.
Replay alone does not discriminate this fault because the real source follows
the same schedule as the replay.

## Reproduce locally

From the repository root, with the recorded Linux ARM64 Docker runtime already
installed and Docker Desktop running:

```sh
python3 experiments/causal_link/run.py \
  --source-cache build/application-search-20261002 \
  --output build/causal-link-reproduction-01
python3 experiments/causal_link/audit.py \
  build/causal-link-reproduction-01 \
  --output build/causal-link-reproduction-audit-01/audit.json
```

Every output must be new. The runner refuses to overwrite an existing directory.
The local Docker socket and immutable image ID are explicit in [run.py](run.py).
The observed runtime is
`sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f`.
Execution is offline, with read-only source and upstream mounts. No GPU, SSH,
physical device, or service account is used.

The source cache must contain the three hash-checked historical Linux sources
and their GPL notice listed in the existing [native adapter](../mcp23017_autonomous/native.py).
The recorded run also preserves these inputs in `build/causal-link-01/upstream`.
The existing [runtime manifest](../../demo/reviewer/runtime-manifest.json)
documents runtime dependencies and upstream source URLs. This prototype assumes
that local image/cache; a clean external reviewer package was not built for this
addition. Rebuilding an image can give a different image ID and requires a
separate recorded qualification, not silently changing the pinned runtime.

To audit saved observations without rerunning the simulation:

```sh
python3 experiments/causal_link/audit.py build/causal-link-01 \
  --output build/causal-link-recheck-01/audit.json
```

The auditor imports the existing independent I2C decoder and live-case checker.
It does not import the stimulus assembler, peripheral model, native bridge or
simulation bench. It checks raw pin ownership, bus framing, native transport,
peripheral state, replay provenance and cross-run effects. A separate ordinary
directed-test table evaluates the same recorded cases; it is not a benchmark of
an external tool or developer productivity.

## Evidence and licensing

The [completion record](../../results/causal_link.json) points to immutable run
inputs, results, audit attempts and preservation checks. Deliberate functional
failures must stay distinguishable from malformed evidence or execution errors.

New bench and runner files are GPL-2.0-only; the independent auditor is
Apache-2.0. The native historical handler excerpts retain their upstream Linux
source, notices and GPL-2.0 license beside each compiled executable. Existing
RTL, peer and support files retain their existing licenses. Reuse of those
components is attribution, not an originality claim.
