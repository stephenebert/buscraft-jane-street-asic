# Break before a diagnostic read consumes an interrupt

Completion notice, October 2: the [application review](../reviews/destructive-read-breakpoint-review.md)
and receipt (`results/mcp23017_effect_breakpoint.json`, not included) report the subsequent
native-source, firmware and integrated public-pin results. The original
selection and pre-execution requirements below are preserved as written.

October 2, 2026. **Selected next application, not an implemented ASIC feature.**
The strongest application from this bounded search is catching a diagnostic
register dump that clears an event before the application can handle it. The
proposed extension compares a read's external effects as well as its returned
data. It would stop before a destructive effect even when both models return
identical bytes.

The intended demonstration is concrete: an input changes, a register dump
silently consumes its interrupt, and the application misses the notification.
The breakpoint identifies the responsible read. Applying the upstream fix
excludes that register from the dump and preserves normal interrupt service.
Selecting an unrealistic model is a diagnostic counterfactual, not the fix.

This is a proposed engineering application of established techniques. It is
not a new Linux bug discovery or a claim that differential side-effect checking
was invented here. The earlier [MCP23x17 experiment](generated-driver-regressions.md)
already models the diagnostic-read defect with authentic C access predicates.
The meaningful next work is to execute the read and handler, then enforce the
effect boundary through the programmable chip's public pins.

## Why this application

Three directions were considered before this round's detailed comparison with
the research archive. This was not a blind restart: the parent conversation
already contained the project's designs and prior results.

| Direction | Main challenge from existing work | Decision |
| --- | --- | --- |
| Search for a minimal legal peripheral response or timing change that breaks a driver | [EcuFuzz](https://chenbihuan.github.io/paper/issta25-chen-ecufuzz.pdf) already uses peripheral emulation and constrained mutations against real systems; [UPPAAL work](https://uppaal.org/texts/FATES03.pdf) generates constrained timed tests. | Useful, but the generic novelty claim is weak. |
| Break before a register read changes interrupt state despite identical reply data | Read side effects and differential execution are established. The residual engineering question is whether our tiny frontend can mediate the precise effect, keep time honest, and produce a useful explanation. | Select the diagnostic-read example; retain the handler race as an adversarial control. |
| Break at acknowledged but not durable writes and inject power loss | [littlefs's emulated block device](https://github.com/littlefs-project/littlefs/blob/master/bd/lfs_emubd.h) already models power loss and out-of-order programming. | Do not lead with another generic power-loss tester. |

The diagnostic example has an understandable practical consequence: observing
a device changes what the application subsequently sees. A payload-only check
can miss that distinction. This directly exercises a limitation of our current
reply-disagreement interface instead of merely running another protocol through
it. That is the application-selection judgment, not comparative evidence.

## Primary evidence and prior art

Linux commit
[`b9b7fb29433b906635231d0a111224efa009198c`](https://github.com/torvalds/linux/commit/b9b7fb29433b906635231d0a111224efa009198c)
extends the MCP23x17 register range excluded from diagnostic reads to cover
interrupt capture. Its [upstream patch explanation](https://lkml.iu.edu/2010.3/06033.html)
explicitly identifies unintended clearing through debugfs. Parent revision is
`b445f6237744df5e8d4f56f8733b2108c611220a`.

[Microchip DS20001952C](https://ww1.microchip.com/downloads/en/DeviceDoc/20001952C.pdf),
sections 3.6.1 and 3.6.4–3.6.5, defines the interrupt effect and its per-port
scope. Use pin-change mode, with one enabled Port A input and Port B inactive.
Do not substitute persistent default-comparison mode. Linux uses 16-bit reads
at stride-two addresses; a read at `0x10` covers both capture bytes. The clear
belongs at the affected byte's last-data-bit boundary. Table 1-5 gives a maximum
600 ns interrupt-disable delay. The serial clock pin is input-only in Table 2-1;
emulator-added stretching is debugger instrumentation, not demonstrated device
behavior.

[Renode](https://renode.readthedocs.io/en/latest/advanced/writing-peripherals.html)
supports read-to-clear fields and callbacks, and warns that extra translated
reads can have side effects. [Mx](https://srg.doc.ic.ac.uk/files/papers/mx-icse-13.pdf)
compares alternatives before external effects and selects a continuation.
Neither mechanism is ours to claim. See the existing
[distinction review](../../semantic-breakpoint-distinction.md). We have not established
that no public project implements this complete peripheral interaction.

Jane Street's [brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
explicitly values hardware debugging utility, distinctive functionality, and
verification. A successful demonstration would support those aspects. It would
not supply a probability of selection or replace the competition's other rules.

## A completed check of the related handler race

Before building a new breakpoint, we checked a second published defect in the
same device family using the exact native C handler. The
[race fix](https://github.com/torvalds/linux/commit/897120d41e7afd9da435cb00041a142aeeb53c07)
moves the zero-interrupt test ahead of destructive reads. Its
[follow-up](https://github.com/torvalds/linux/commit/884af72c90016cfccd5717439c86b48702cbf184)
also releases the mutex on that early exit. The pre-fix source is
`50bdc4d44110acb5f45670227b16b9fbbaf08527`.

The [predeclared plan](../../../experiments/mcp23017_irq_preflight_plan.json) covers
three source versions, four event placements and two register models.
**All 24 native cases executed; all 14 acceptance comparisons passed.** For an event
injected after a zero `INTF` snapshot:

| Handler and model | Child notifications | IRQ pending at end | Mutex released |
| --- | ---: | --- | --- |
| Old, clearing model | 0 | No | Yes |
| Old, non-clearing mock | 0 | Yes | Yes |
| Intermediate race fix, clearing model | 0 | Yes | No |
| Complete fix, clearing model | 1 | No | Yes |

In the old handler, both models return exactly the same first-invocation
register sequence: `INTF=0, INTCAP=1, INTCON=0, DEFVAL=0, GPIO=1`. Their first
IRQ-effect disagreement occurs at `INTCAP`. A return-value-only comparison
therefore misses this earlier difference. Later register replies may differ.

The mock does **not** repair the old handler: the cached GPIO state also loses
the edge. This unfavorable finding is why the race is a secondary check, not
a story about a mock passing a regression that the real device fails.

The shim executes an unchanged extracted handler with atomic register reads,
one rising input, explicit service opportunities and a checked lock-state
counter. It does not execute Linux, debugfs, a real mutex, I2C, RTL or physical
hardware. It does not implement the proposed effect breakpoint. An independent
review checked the initial extracts, traces and comparisons. A second run adds
license packaging; all 24 traces are identical. Both runs remain available.

The receipt (`results/mcp23017_irq_preflight.json`, not included) binds final sources and
results. Reproduce with a local C compiler and the verified offline cache:

```sh
python3 experiments/mcp23017_irq_preflight.py \
  --source-dir build/application-search-20261002 \
  --output build/mcp23017-irq-fresh
```

Use a fresh output directory. The receipt lists the required pinned Linux URLs
and hashes for reconstructing the cache; the launcher never downloads. The new
launcher, generated native shim and upstream handler derivatives are
GPL-2.0-only, separately from the main project's license. Generated output
includes the full Linux GPL license and corresponding source. It is not added
to the existing reviewer release bundle.

## The smallest decisive next experiment

Freeze the following requirements before executing the new application. Stop
after these gates; do not launch another broad originality search or repeat
the earlier tied AI diagnosis pilot to seek a favorable result.

1. **Causal application check.** Execute the real diagnostic-read decision and
   read path, followed by the unchanged handler, against a bounded device model.
   Use an input event before the dump and before normal service. The old range
   must permit the destructive capture read and lose the notification; the
   fixed range must omit it and deliver exactly one notification, with IRQ
   deasserted after legitimate service and locks released. No-dump and no-event
   controls must pass. Source excerpts with shims must remain labeled as such;
   eventual full-system execution is a separate integration step.
2. **Effect comparison.** Compare proposals containing the returned bytes,
   IRQ transition, event consumption and commit boundary. Compare external
   behavior, not implementation-specific model state. The first data replies
   must agree while the pending interrupt effects disagree. Stop before that
   effect. A non-clearing alternative is explicitly an inadequate mock; a
   chosen counterfactual must never be reported as a faithful hardware repair.
3. **Chip feasibility gate.** Preserve production RTL. Before porting the
   application, prove a program of at most 64 words drives the IRQ effect at
   the specified byte boundary within 600 ns at 20 MHz, preserves IRQ across
   bus direction changes, and handles the two-byte read. A host callback after
   a completed byte is not an acceptable timing substitute. The effect
   selection must be staged before emission. The exact implementation remains
   unresolved; the existing EEPROM transmitter cannot be assumed adequate.
4. **Pause correctness.** Keep a run without debugger-added holds showing the
   original failure. Declare controller behavior and hold bounds. New events
   during a hold must invalidate an outdated effect proposal even if data still
   agrees; accept only a fresh proposal or abort without committing it. Reject
   a hold that creates the failure or silently freezes device time. Physical
   human-speed selection is not established by stopped simulation time.
5. **Capable baseline.** Give an ordinary effect-aware model with callbacks the
   same source, event schedule, register data and IRQ observations. Compare
   ordinary fixed-model runs and selected continuations. Require identical
   application results and pin behavior for a selected interpretation. A trace
   logger that observes IRQ must be allowed to identify the fault too.

The small experiment can disprove the application's value for our chip: reject
it as the new lead if the authentic read path does not produce the claimed
notification loss, the fixed range does not restore delivery, a pause creates
the failure, effects cannot meet the chip's resource/timing limits, or freshness
cannot be enforced. If the capable callback supplies the same diagnosis and
control, retain the application as a concrete demonstration but do not claim
additional diagnostic power or productivity. The earlier comparison ties remain
unchanged.

The proposed contribution is deliberately narrow: **a peripheral breakpoint
that mediates differing interrupt effects of an otherwise identical read,
before the effect occurs, under explicit time and event-validity bounds.**
Demonstrating that integration is the next engineering task. It is not yet a
completed result or a proven globally unique capability.
