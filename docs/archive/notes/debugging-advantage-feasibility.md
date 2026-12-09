# Practical debugging advantage: feasibility review

October 2, 2026. Stephen asked whether we could establish an advantage over
the capable alternatives that matched the demonstrations. This bounded review
reopens that question at his request. It changes no chip, model, prior result
or acceptance criterion, and runs no new participant study.
The [source-bound record](../../../results/debugging_advantage_feasibility.json)
identifies the inspected files and preserved evidence.

**Finding:** no immediately convincing, small superiority experiment survived
the source review. The existing contribution remains useful, but faster or
more reliable debugging is unmeasured. A tie is preserved as a tie.

## Correct the scope of the earlier comparison

“Ordinary tools matched our outcomes” should be read narrowly: our experiments
used capable in-house comparators on the same engine. The live pilot did not
measure an off-the-shelf competing product, the work needed to integrate one,
or human debugging time. It cannot establish that a stock alternative is
equally convenient. It also supplies no evidence that our interface is easier.

The [frozen live plan](../plans/live-debugging-pilot-plan.md) explicitly grants both
arms the same models, observations, held transaction, timing advances,
selection, authorization and launch checks. Both may select the disagreement
predicate. The [recorded result](live-debugging-pilot-review.md) remains four
participants at 5/5 missions, five sessions and six commands each. The earlier
report-only pilot remains a 16/16 tie.

Source inspection makes the smallest counterexample concrete:

```text
--arm generic --hold disagreement
--arm semantic --hold disagreement
```

In [the launcher](../../../tools/live_eeprom_session.py), the arm affects the default
hold predicate and is recorded as metadata. Once that explicit predicate is
supplied, [the interactive fixture](../../../test/test_live_eeprom_session.py) uses
the same `should_pause`, `observation`, `choose` and `respond` paths, without
branching on the arm label. Both inherit `EepromSession.authorize` and
`mark_launched`, including the expiry check immediately before resume. No custom
baseline callback is necessary to obtain this configuration. This is a source
finding, not a new execution-equivalence proof or measured developer-effort result.

## Three hypotheses considered

| Hypothesis | Strongest counterargument | Decision |
| --- | --- | --- |
| More accurate diagnosis or fewer restarts during a held transaction | The existing generic interface can use the identical stop condition and continuation machinery with the same information. Harder driver examples would not remove this overlap. | Do not repeat this pilot. |
| Less work to adapt the feature to a new device | EEPROM and MCP23017 currently have separate device-specific session classes. The reviewed code does not establish a reusable public adapter that makes a new device substantially easier. Removing the common helpers from our comparator solely to make it do extra work would distort the comparison. | Plausible future hypothesis; prerequisite integration evidence is missing. |
| Better decisions about a firmware fix versus a chip limit | The SPI exclusion is useful, but a short conventional dependency argument already predicted its bound. The current task is synthetic and a capable comparator may use timing/formal analysis. | Keep the exclusion and repair evidence; do not run another known-answer pilot. |

The code reviewed includes [EEPROM mediation](../../../experiments/eeprom_breakpoint.py),
[MCP23017 mediation](../../../experiments/mcp23017_effect_model.py), and the
[effect integration](../../../test/test_mcp23017_effect_integration.py). The latter's
baseline also stages the effect before the byte boundary; it is not a slow
post-byte host callback. See the [SPI dependency review](../../spi-capability-review.md)
and [repair/exclusion result](spi-g6-capability-review.md) for the separate
firmware decision example.

As an external sanity check, Renode's primary documentation provides custom
Python peripherals, hooks and a register modeling framework. These are credible
baseline facilities to permit, not evidence of a completed port of our workflow.
No Renode implementation or product benchmark was run. See
[Python integration](https://renode.readthedocs.io/en/latest/basic/using-python.html)
and the [peripheral modeling guide](https://renode.readthedocs.io/en/latest/advanced/writing-peripherals.html).
The [existing pinned prior-art comparison](../../semantic-breakpoint-distinction.md)
retains stronger generic precedents and its own precise source limits.

## A fair future test, if an integration benefit becomes concrete

Use one unfamiliar, source-grounded device/effect with a complete shared
specification. Freeze the interfaces, task and acceptance cases before any
participant works. Give an independent generic API its native hooks, models,
safety/timing primitives, documentation and automation, including an equivalent
comparison callback. Treatment may use an already-existing reusable package;
do not build a bespoke treatment after seeing baseline failures.

Measure whether the first submitted adapter satisfies the complete live
contract without repair, then report repair rounds as a secondary outcome.
Withhold test instances rather than required semantics. Preserve every failure.
A tie, additional treatment correctness failure, or comparably small ordinary
callback defeats the claimed advantage for that task. Do not switch the device
or success metric after seeing results. AI adapter trials would be engineering
pilots, not evidence of human productivity.

This study is **not started**. The source-only gate did not justify its setup
cost or a new reusable-API development project merely to obtain a favorable
comparison. Human effort remains a possible future question, not an award
requirement or a result we can infer from the current tests. Preserve the
working demonstration, honest scope, comparison ties and frozen ASIC evidence.
