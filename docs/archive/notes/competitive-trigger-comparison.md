# A measurable competitive target

October 3, 2026. Stephen wants a defensible advantage over existing GitHub
projects. The completed [routed replay and reviewer handoff](reviewer-autonomous-review.md)
strengthen our evidence. A separate, actual competitor check now informs what
we should improve. [Its receipt](../../../results/competitive_trigger_feasibility.json)
preserves the public source identities, candidate program and measured results.

## What the comparison established

Using [Tempo's pinned public implementation](https://github.com/satyaammu93/jane-street-asic-2026/tree/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator),
we assembled an equivalent one-shot trigger with its unchanged assembler and
loaded it through its public host interface. Its unchanged RTL ran at the
documented 50 MHz with one engine; the second was available but unnecessary.
All four saved first-read waveforms produced one event in the intended Port B
data byte, with no host commands after arming and no SDA/SCL/IRQ drive.

| Measured property | Our current program | Tempo candidate |
| --- | --- | --- |
| Tested trigger placement | Passes within the existing coupled 36-case application | Passes four recorded-input trigger checks |
| Program storage used | 57 × 16 = 912 bits | 59 × 24 = 1,416 bits |
| Qualifying falling edge to output | 200.001–225.001 ns at 20 MHz | 90–95 ns at 50 MHz |

These are different clock rates at their respective documented settings; we
did not slow the competing engine to obtain a favorable result. The storage
figures describe these two implementations, not optimal programs or equivalent
chip area/power. The competing check replays previously recorded inputs: it
does **not** close the loop through the peripheral and native driver, reproduce
all 36 outcomes, or validate physical timing at 50 MHz.

Even this small positive result removes a proposed differentiator: the
essential autonomous trigger is available on another engine. There is no
measured speed advantage. Our program has a smaller instruction encoding in
this check, but that alone is a weak reason to prefer the submission.

The second source review found that
[Loom's supplied EEPROM firmware](https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/firmware/i2c_slave_eeprom.loom)
already implements wrong-address handling, NACK release and START/STOP
recognition. These are firmware policies that an equally capable baseline may
reuse. They cannot honestly be presented as newly invented recovery primitives.

## Chosen improvement to investigate

Make the useful job **arm once, recognize the chosen transaction amid ordinary
traffic, reproduce the race and check whether the driver repair preserves the
event**. Our current fixture expects the target transfer first; unrelated bytes
or NACKs fault the program. Removing that requirement would make it more useful
on a normal bus. A small declarative recipe may reduce adaptation mistakes;
that is a hypothesis, not a demonstrated productivity result.

Start with a bounded bytecode prototype on the current chip, before building a
generic language or changing silicon. Preserve the existing one-shot program
and successful application. Parameters should cover device address, pointer,
data-byte/edge placement and output pin/level. Explicitly state supported
single-controller timing, startup and partial-transfer recovery.

The next gate must freeze expected results before modifying the program:

1. Supply seven prefixes: none, another address, another register, address
   NACK, pointer NACK, legal STOP after a partial intended command, and repeated
   START to another address. Follow each with the correct target transaction.
2. Require one event in the selected byte, no manual rearm, no bus interference
   and no false event. Matching no-target controls must produce zero events.
3. Run both existing bus rates/phases and address/offset variations. Replay the
   three authentic handlers after qualifying target events.
4. Reject the proposed scope if it misses a target, triggers on a distractor,
   needs host intervention, changes bus timing or exceeds the present program
   budget. Preserve failures instead of silently narrowing the declared cases.

This would first establish an improvement over **our own current application**.
For a competitive capability claim, port the same recipe and recovery algorithm
to unchanged Tempo RTL using its normal assembler, host interface, both engines
if useful and documented clock. Apply the same peer, native handlers and wire
observer. Record event accuracy, false events, missed targets, manual rearms,
latency and instruction storage. If it meets the same requirements, retain the
tie; better packaging does not change that result.

Only evaluate easier adaptation after both implementations are capable and
complete. Give independent reviewers equal information and held-out recipe
changes, then measure predefined errors or interventions. Time spent building
the competing adapter is not a fair comparison with our already built example.

This is a concrete route to seek a narrow, useful advantage. We do not yet have
evidence for superiority over Tempo or Loom, an overall GitHub ranking, or a
Jane Street selection probability. No current working feature or unfavorable
comparison has been removed to improve the narrative.
