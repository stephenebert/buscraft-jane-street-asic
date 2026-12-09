# A breakpoint before a diagnostic read consumes an interrupt

October 2, 2026. This application tests an effect-aware peripheral breakpoint:
two device interpretations return the same register byte, but disagree about
whether reading it consumes an interrupt. The debugger holds before emitting
the byte, shows that difference, and stages the chosen effect into a 63-word
program running on the unchanged programmable-ASIC RTL.

The source-grounded problem is a historical Linux MCP23017 diagnostic dump.
The [upstream fix](https://github.com/torvalds/linux/commit/b9b7fb29433b906635231d0a111224efa009198c)
excludes interrupt-capture registers from ordinary debugfs reads. Reading them
can consume an event before the interrupt handler services it. This is an
application of established comparison and read-side-effect techniques, not
a new bug discovery or proof of global uniqueness.

## What a developer sees

1. A modeled GPA0 input rises. Its capture value is `1`, and active-low IRQ is
   asserted. One queued handler is deliberately delayed until after the dump.
2. The old diagnostic path reaches `INTCAPA` at register `0x10`. Both proposed
   replies are `0x01`. The faithful interpretation consumes the pending event
   and deasserts IRQ; the deliberately inadequate mock preserves it.
3. The breakpoint exposes this effect disagreement before the response
   launches. A data-only comparison would see agreement at this boundary.
4. Selecting the faithful interpretation lets the firmware apply the effect
   at the byte boundary. The subsequent old diagnostic/handler sequence loses
   the notification. The ordinary callback baseline reproduces that loss too.
5. Using the upstream fixed diagnostic range skips the destructive dump read.
   The legitimate handler then delivers one notification and clears IRQ.

Selecting the nonclearing mock is a diagnostic counterfactual. It may retain a
notification but leaves IRQ stuck after normal service, so it is not a device
fix. An effect disagreement is also not automatically a software bug: the fixed
driver reaches the same disagreement during its legitimate handler read. The
read's context matters.

## Evidence and acceptance

**All seventeen integrated cases and 469 acceptance checks passed.** Selected
clears occurred nine core cycles (450 ns) after the affected byte's eighth
falling edge, within the 600 ns bound. The same-data stale choice was rejected
before response launch.

The separate receipt audit passes 1,044 consistency/semantic checks and rejects
all sixteen deliberate record mutations, including extra, early, late and
missing IRQ transitions. A direct observer review also rejects a pulse after
a completed clear. These are checker tests, not additional application trials.

| Source and interpretation | Notifications | IRQ after dump | IRQ after handler |
| --- | ---: | --- | --- |
| Old range, faithful clearing model | 0 | Cleared | Cleared |
| Fixed range, faithful clearing model | 1 | Pending | Cleared |
| Old range, inadequate nonclearing mock | 1 | Pending | Stuck pending |
| Fixed range, inadequate nonclearing mock | 1 | Pending | Stuck pending |

These outcomes agree for ordinary callbacks, paired selection without an
extra decision wait, and paired selection with a 500-cycle wait.

The [original plan](../notes/destructive-read-breakpoint-plan.md) remains the pre-execution
record. The result receipt (`results/mcp23017_effect_breakpoint.json`) records
the completed runs, source and artifact hashes, acceptance checks and retained
attempts. The final integrated run is `build/mcp23017-effect-integration-03`.

The native gate executes unchanged Linux `regmap_read_debugfs`, its range/cache
helpers, regmap filtering/read functions, `mcp_read` and `mcp23s08_irq`, with
explicit native shims. Sixteen cases and 54 checks passed; ten integrity and
transport tests passed. Old and fixed variants use the same extracted handler;
the selected precious-register range changes. Native pthread mutexes are
checked for balanced acquisition/release. Cached configuration reads remain
cached rather than being invented as extra I2C traffic.

The independent firmware gate passed twelve public-pin cases: clearing after
byte A, clearing after byte B, or preserving IRQ, with two controller rates and
two decision delays. The selected clear occurred nine 20 MHz core cycles
(450 ns) after the eighth falling SCL edge. Two corrupted timing traces were
rejected. Port-B clearing is a firmware control; the application keeps Port B
inactive and does not claim that its read clears Port A.

The integrated workload has seventeen frozen cases: old/fixed source,
faithful/nonclearing interpretations, ordinary fixed-model and paired runs,
zero/500-cycle decision delays, no-dump/no-event controls, and a stale-choice
rejection. Native read requests become real two-byte I2C exchanges at public
RTL pins. C receives bytes sampled by the controller and the resolved IRQ pin,
not predicted model values. Separate wire decoding and effect observations
check the transaction, IRQ direction, timing and native-result bindings.

The capable baseline uses the same engine with one known model and effect
callbacks. Agreement with it is a correctness control. It does not establish
better diagnosis, productivity, exclusive capability or hardware necessity.
Earlier unfavorable comparison ties remain unchanged.

## Timing and scope

[Microchip DS20001952C](https://ww1.microchip.com/downloads/en/DeviceDoc/20001952C.pdf),
Figure 1-7 (printed page 9), anchors interrupt-disable delay at the falling
clock edge ending the affected byte's final data bit. Table 1-5 bounds it at
600 ns. This experiment checks a 12-cycle bound at 20 MHz. A host callback
after the byte is too late to stand in for the firmware's effect.

P0/P1 carry SDA/SCL; P2 is active-low IRQ. P3 is an explicit debugger policy
input, staged before the byte, and is not a physical MCP23017 pin. The
transmitter streams each byte without target-added clock holds within it.
Host-assisted framing and byte-boundary holds remain instrumentation: the
MCP23017 has an input-only SCL pin. A zero decision-delay case still includes
that framing. The independent native causal test has no I2C/debugger holds.

The integrated 500-cycle wait is time spent awaiting a decision, not a claim
of exactly 500 additional end-to-end bus cycles. It can overlap an existing
controller low phase. Proposal lifetime is bounded through commit, including
byte transmission, by 4,096 core cycles. A new input during the hold invalidates
the old proposal even when its reply byte remains unchanged. The stale control
proves rejection before response launch and before cleanup; it does not prove
post-abort IRQ preservation or recovery.

This is a bounded native-source and digital-RTL experiment. It runs one
configured Port A input in pin-change mode, with flat-cache/scheduling shims.
There is no full Linux kernel, physical input-to-IRQ timing measurement, analog
validation, arbitrary clock-phase sweep, human-speed physical selection or
support for input changes after successful byte launch. No silicon was tested.
Production RTL and prior physical-design evidence are unchanged.

## Reproduce locally

Use the existing local Python/cocotb and OSS CAD Suite runtime plus a C compiler.
The source cache is offline and hash-checked. Required source URLs and hashes
are in the receipt's native manifest; the Linux license is retained beside
the exact full sources and excerpts in each generated native directory.

```sh
.venv/bin/python -m pytest -q \
  test/test_mcp23017_debugfs_source.py test/test_mcp23017_effect_model.py
.venv/bin/python tools/check_mcp23017_effect.py \
  --output build/mcp23017-effect-fresh
.venv/bin/python tools/audit_mcp23017_effect.py \
  --experiment build/mcp23017-effect-fresh \
  --output build/mcp23017-effect-fresh-audit
```

Use a fresh output directory: the runner refuses to overwrite evidence. The
reviewer container has a subsequent [packaging extension](../notes/reviewer-mcp23017-plan.md);
its validation is separate from this original native run. Historical submission
bundles are unchanged. Keep generated native binaries with their complete
source, attribution and GPL license set; see
[third-party materials](../../third-party-materials.md).
