# Independent predictions for the interrupt-race map

Declared on 2026-10-06, before this sweep executes the DUT. These predictions
were derived from the three retained, unchanged upstream driver sources, the
official current datasheet, the existing digital peer, and the controller action
schedule. Earlier before/late/no-event results were already known; this is not
blinded discovery of an unknown defect. `plan.json` is the machine-readable
pre-execution declaration. Preserve it unchanged after the first run.

## The question

Does the observed application result change for the reason the source code
suggests when one persistent GPA0 rise moves across selected register-read
boundaries? The circuit must create every non-control input itself, including
when the repaired driver omits the old driver's later reads. A absent event is
not a successful repair.

The initial INTF transfer is common to all revisions. After recognizing that
transfer through address 0x20, pointer 0x0e, and read address 0x41, the downloaded
program waits a fixed number of core clocks and raises P2. It never waits for
INTCAP or GPIO. Those later transfers are legitimately absent from the repaired
zero-flag path. Its program fits the same 64-word memory and uses the existing
ISA; only the program changes between timing points.

## What comes from sources, and what comes from the fixture

The [original Linux fix][race] moves the zero-flag check ahead of subsequent
register reads. The preceding source checks only after reading capture and
GPIO, so a new input can be consumed without reaching event dispatch. The
intermediate source's early return retains its mutex. The [follow-up][unlock]
replaces that return with the existing unlock path. These are known upstream
bugs and repairs, not defects newly discovered by this project.

The [Microchip datasheet][datasheet], DS20001952E sections 3.5.8–3.5.9 and
3.6.1–3.6.5, identifies interrupt flags, capture, per-port clear behavior, and
clearing after the last data bit is clocked out. In change-detection mode,
clearing establishes the new baseline. A pending interrupt remains until the
associated capture or GPIO read clears it.

The ideal digital peer makes two additional choices: it snapshots all eight
bits when a byte begins transmission, and commits read-clear on the terminal
falling edge with zero propagation delay. The datasheet does not establish the
first choice as the physical sampling aperture. The sweep can validate this
source-grounded digital scenario; it cannot measure the real part's race-window
width or resolve behavior for an input exactly coincident with an internal
sample or clear.

Linux CPU execution and socket waiting pause the RTL simulation clock. To avoid
a repaired early return suppressing a future stimulus, a measurement-only
counter records the first parent IRQ completion relative to ARM. Afterwards the
guest performs exactly 300 existing clock queries, each advancing 5 us. It still
uses actual kernel IRQ dispatch, complete driver modules, and ordinary GPIO
ioctls. No host loader operation or forced input occurs after ARM. The counter
must exclude probe-time unmasking. The query schedule is identical across
variants and does not change the first old-driver service.

## Predictions and selected timing points

For any point before the first INTFA byte snapshot, all variants should report
one rising input, clear the interrupt and allow a subsequent GPIO-value ioctl.
For a rise after that snapshot, the first INTF word is zero in this model.

- Old source: no notification if INTCAPA or GPIOA consumes the new input before
  the final GPIOA clear; one later notification if the input occurs after that
  clear and remains pending for redispatch.
- Intermediate repair: no notification, pending GPA0 interrupt, and a blocked
  ordinary GPIO-value ioctl because the initial zero-flag return kept the mutex.
- Complete repair: one notification after real IRQ redispatch, cleared interrupt,
  and a completed GPIO-value ioctl.

The no-event control should produce no notifications; only the intermediate
repair should block the post-read. The before-service control should produce
one notification with post-read progress in every variant.

Nominal offsets below count from the first INTFA byte snapshot. Actual P2 must
be independently decoded, with a predeclared recognition/SET allowance of
0–2 us after the requested delay. The first old-driver service has 5 us
controller phases; its two-byte reads take 530 us, with 5 us pre-transfer idle.
These nominal locations are derived from controller actions, not a new DUT run.

| Delay | Intended old-driver wire interval | Old | Intermediate | Complete |
| --- | --- | --- | --- | --- |
| 10 us | INTFA data byte | Consumed, 0 events | Blocks, 0 events | Delivers 1 |
| 90 us | ACK between INTFA and INTFB | Consumed, 0 events | Blocks, 0 events | Delivers 1 |
| 120 us | INTFB data byte | Consumed, 0 events | Blocks, 0 events | Delivers 1 |
| 450 us | INTCAP command phase | Consumed, 0 events | Blocks, 0 events | Delivers 1 |
| 575 us | INTCAPA data byte | Consumed, 0 events | Blocks, 0 events | Delivers 1 |
| 665 us | INTCAPB data byte, after A clear | Consumed, 0 events | Blocks, 0 events | Delivers 1 |
| 1100 us | GPIOA data byte | Consumed, 0 events | Blocks, 0 events | Delivers 1 |
| 1300 us | After initial GPIO transaction | Delivers 1 | Blocks, 0 events | Delivers 1 |

The late point tests the upper side of the predicted consumption window. In
particular, the 665 us input is too late for the first INTCAPA clear but remains
vulnerable to the subsequent GPIOA read. At 1100 us the model has already sampled
the GPIOA reply but has not committed its clear; the expected reply and clear
therefore refer to different instants. That interpretation is deliberately
qualified by the peer's stated byte-snapshot semantics.

## What would disprove the interpretation

A case counts only after independent trace analysis confirms the intended P2
edge, common anchor, actual register bytes and clears, loaded firmware,
unchanged driver identity, and clock-query schedule. Actual placement outside a
declared interval is a fixture-qualification failure. It must not be counted as
a lost or delivered driver event.

After qualification, a complete-repair lost/duplicate event, leaked lock or
uncleared pending IRQ contradicts the prediction. So does delivery by the old
driver inside the declared consumed interval, or loss after its final clear.
The audit must report these as prediction disagreements, preserve all raw
observations, and avoid modifying this plan to match the result. A blocked read
is observed for ten seconds of guest time and needs a recorded kernel stack;
that is a bounded progress observation rather than proof of infinite blocking.

Additional evidence-corruption checks should alter event placement, notification
counts, query accounting and loaded program identity independently. Their
rejection supports the observer's ability to detect mistakes, not immunity to
all common-mode errors. No result here establishes physical reliability,
debugging-speed superiority, human preference, or competition selection odds.

[race]: https://github.com/torvalds/linux/commit/897120d41e7afd9da435cb00041a142aeeb53c07
[unlock]: https://github.com/torvalds/linux/commit/884af72c90016cfccd5717439c86b48702cbf184
[datasheet]: https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP23017-MCP23S17-16-Bit-IO-Expander-with-Serial-Interface-DS20001952.pdf
