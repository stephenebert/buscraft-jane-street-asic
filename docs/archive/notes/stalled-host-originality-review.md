# What is ours, and what is established

October 10, 2026. A bounded provenance review following the
[stalled-host comparison](stalled-host-review.md). This note distinguishes
authorship, practical advantage and originality; none implies the other.

**This is our project-developed implementation and application. We cannot
claim that nobody else has an equivalent on GitHub, or that we invented its
underlying techniques.** The recent result strengthens the practical case for
an existing design choice. It does not turn watchdog recovery into a new
invention.

## The development record

- Commit `cd6074c188e31ec7f3bc37cad91f812741cafea8`, September 20, already
  contains the programmable core's `PAUSE`, `RESUME` and `LIMIT` watchdog.
  Its watchdog advances while running, including during a pause, and releases
  output directions on expiry. This precedes the October 10 stalled-host
  experiment; the experiment did not add this hardware to create a difference.
- The [September 27 candidate review](../../semantic-breakpoint-prior-art.md)
  records the project’s proposal and subsequent narrowing of a peripheral
  disagreement breakpoint. Its independent first-pass process does not imply
  independent invention of every ingredient.
- The [follow-up source review](../../semantic-breakpoint-distinction.md) explicitly
  credits earlier comparison and selection techniques and narrows our claim
  to the timed peripheral application and its integration.
- Commit `22f31ea277fcb83b361ebfd0d85670b1f7985829` freezes the new
  stalled-host firmware, fixture and original observer. The production Buscraft
  RTL is unchanged. The result is a new experiment with an existing mechanism.

Git history establishes what is recorded in this repository. It cannot prove
worldwide priority or that an idea was never encountered elsewhere. Later work
was deliberately informed by published research, datasheets and competing
implementations; it should not be described as wholly uninfluenced by them.

## Known ingredients and the remaining contribution

| Ingredient | Existing primary evidence | What we can claim |
|---|---|---|
| Hardware action when control software stops responding | The [Linux watchdog API](https://docs.kernel.org/watchdog/watchdog-api.html) describes autonomous hardware response to missing software notifications. | Our per-engine expiry behavior and its measured use in this instrument, not invention of watchdogs. |
| Waiting for input with a timeout and releasing protocol outputs | The [pinned Tempo core](https://raw.githubusercontent.com/satyaammu93/jane-street-asic-2026/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/src/tempo_core.v) counts unsuccessful blocking observations, resets that count on progress and releases directions on fault. | A distinction between a whole-operation budget and this per-wait budget. Our stronger Tempo firmware achieves the former too. |
| Comparing alternatives before external effects, selecting and continuing | [Mx, ICSE 2013](https://srg.doc.ic.ac.uk/files/papers/mx-icse-13.pdf) synchronizes multiple software versions and handles divergence before external system-call execution. | Our timed peripheral debugging application; the general comparison pattern is established. |
| Releasing a stuck I2C bus to enable recovery | The [Linux I2C fault-injection guide](https://www.kernel.org/doc/html/latest/i2c/gpio-fault-injection.html) documents the effects of held lines and recovery testing. | Our tested recovery workflow under its declared power, clock, controller and deadline assumptions. |

For the completed RTL comparison, both capable implementations pass eight of
eight recovery cases while preserving UART. Flex uses its existing watchdog
without a status feedback connection or timer changes in the UART peer. Our
capable Tempo port needs those additions. This is evidence of lower support
requirements for these implementations, not proof of an exclusive capability
or a minimum-cost implementation of either design.

## Scope and attribution

This review read the project history and prior-art records, then rechecked the
linked public sources above. It is not a new exhaustive GitHub survey. Earlier
bounded reviews found no complete equivalent in their cited paths; that wording
must retain its date, scope and uncertainty. The successful Tempo port itself
demonstrates that another engine can support the recovery behavior.

Our repository also includes or uses third-party materials: the Tiny Tapeout
template, vendor models, Linux/Zephyr code, and toolchains. The comparison uses
Tempo's unchanged RTL and assembler with its upstream license. These materials
remain separately attributed; see [NOTICE](../../../NOTICE),
[the inventory](../../third-party-materials.md), and the comparison evidence archive.
Neither those materials nor the historical driver bugs are claimed as ours.

Suggested submission wording: **“We developed a programmable protocol
instrument and demonstrated its timed debugging and recovery workflows. In
our stalled-host comparison, an existing per-engine watchdog met the same
recovery contract as a capable Tempo implementation with less supporting
firmware and wiring. We credit the established techniques and upstream code
that make the work possible.”**
