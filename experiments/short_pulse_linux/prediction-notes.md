# Short pulses: predictions before execution

Declared on 2026-10-10. `plan.json` fixes the twenty Linux boots, signal
placement, observation horizon and predictions. It must be hashed with this
file before executing the new DUT matrix. These predictions use previously
known persistent-event results; they are not blind discovery.

## The useful question

A GPIO input can rise and return low before the driver reads it. Does the
application receive that rising event? This extends the existing real-kernel
regression to finite pulses while the second engine runs UART. No circuit,
upstream driver or baseline package is repaired by this experiment.

Source inspection changed the preliminary expectation: **the complete race
repair is still predicted to lose the short pulses in this matrix.** Keeping
that result would characterize an important boundary of the example; it would
not be an experiment failure merely because the repaired driver does not win.

## The decisive source predicate

Read the exact pinned `mcp23s08_irq` functions listed in the plan. Both versions
derive `gpio_set` from the eventual GPIO register read. For GPA0 in input-change
mode with a rising-only client, their dispatch condition reduces to:

```c
(gpio_bit_changed || intcap_changed) && irq_rise && gpio_set
```

The high captured value can make `intcap_changed` true while `gpio_set` is
false. In that situation the driver does not dispatch a rising child IRQ.
The falling branch is disabled by the user's rising-only request. Hardware
can nevertheless latch a falling transition and request another parent service.

The old version tests zero INTF after the later reads and the cached GPIO
update. The complete repair tests it immediately and goes through the unlock
path. Consequently the known early persistent rise remains lost only in the
old version; moving that check does not remove the later GPIO-high condition.

This analysis concerns historical pinned revisions. It neither diagnoses
current Linux generally nor claims discovery of a new upstream defect.

## Peripheral evidence and explicit choices

[Microchip DS20001952E][datasheet] distinguishes captured input from current
GPIO, preserves the first capture while pending, and clears the associated
interrupt after a capture/GPIO read. Sections 3.5.8–3.5.10 and 3.6.1–3.6.5
support that distinction. A later transition after clearing can interrupt again.

Our peer's whole-byte transmission-start snapshot, terminal-falling-edge clear,
and comparison-baseline update are explicit digital modeling choices. We do not
infer a physical sampling aperture or minimum detectable pulse width from them.
The selected transitions avoid exact modeled sample/clear coincidences.
Before accepting results, independently check capture/pending behavior and both
pulse edges against the raw pin observations.

## Frozen matrix and predictions

Both variants use the same common-prefix recognizer, then a fixed delay from
the first INTFA read-address ACK. No program waits for the driver's later
capture/GPIO transactions. Delays are 10 us and 1300 us; pulse widths are 50 us,
1200 us and 2000 us. Persistent and no-event controls occur at both positions.

| Position | Input | Old notifications | Complete-repair notifications |
| --- | --- | ---: | ---: |
| 10 us | 50 us pulse | 0 | 0 |
| 10 us | 1200 us pulse | 0 | 0 |
| 10 us | 2000 us pulse | 0 | 1 |
| 10 us | Persistent rise | 0 | 1 |
| 10 us | No event | 0 | 0 |
| 1300 us | 50 us pulse | 0 | 0 |
| 1300 us | 1200 us pulse | 0 | 0 |
| 1300 us | 2000 us pulse | 1 | 1 |
| 1300 us | Persistent rise | 1 | 1 |
| 1300 us | No event | 0 | 0 |

All twenty cases should complete the normal GPIO-value ioctl and finish without
a pending interrupt. The controls are repeated configuration checks, not four
distinct forms of electrical stimulus.

The retained earlier persistent-input traces provide known reference intervals:
after the early trigger, the complete repair's later INTCAPA clear is near
1155 us and GPIOA snapshot near 1605 us relative to the common anchor. After the
1300 us trigger, both variants' delivering-service INTCAPA clear is near
2250 us and GPIOA snapshot near 2700 us. The old initial GPIOA clear is near
1155 us. These are prior modeled timings, not new pulse observations or
physical timing guarantees. The new audit must verify the actual ordering.

The 50 us pulse returns low before the capture clear: expected interrupt
capture history is `[1]`. The 1200 us pulse falls after the relevant capture
clear but before the delivering-service GPIO snapshot; the new falling
transition can latch capture zero, giving `[1, 0]`. Its rising notification
still fails the later GPIO-high predicate. The 2000 us pulse also gives
`[1, 0]`, but in predicted delivery cases remains high through that GPIO
snapshot. Old early cases still lose the initial rising notification; later
falling-only service must not invent one. A persistent rise gives `[1]`, and
no-event gives `[]`.

These histories concern interrupt captures after ARM, not every INTCAP read.
Additional parent interrupt service is legitimate. We test exactly one
userspace rising notification where predicted, not exactly one parent IRQ.

## Observation and disproof

At 20 MHz, the widths are 1000, 24000 and 40000 core clocks. Actual high duration
must equal the requested cycle count. Recognition may add the retained 0–2 us
allowance to the programmed delay, so the latest falling edge is no later than
3302 us after the common anchor.

The local guest changes only its query budget from 300 to 1000, supplying
5 ms of explicit idle after the first parent service completes. This alone
reaches every falling edge; driver transfers advance additional clocks.
Keep the existing 1.5 s guest quiet observation and normal post-read check.
The peer UART must decode correctly and retain its isolated public output/OE
timing across the complete capture.

A correctly placed pulse with a contrary notification count is a prediction
discrepancy, not grounds to rewrite this plan. Missing edges, incomplete queries
or wrong images are qualification failures. Preserve both categories. A pending
interrupt at completion, blocked read, duplicate rising event or changed UART
timing likewise remains visible.

This provides a practical regression stimulus and a driver-assumption test.
It does not establish a new verification method, better debugging than other
capable instruments, a repaired short-pulse driver, physical operation or
competition selection probability.

[datasheet]: https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP23017-MCP23S17-16-Bit-IO-Expander-with-Serial-Interface-DS20001952.pdf

