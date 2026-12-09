# Recognize the driver race after unrelated traffic

The trigger no longer needs the target transaction to be the first thing on
the bus. A new 61-word program tolerates the declared intervening traffic,
then generates its event at the selected edge of a later register read,
without a host command or ASIC change. This makes the existing MCP23017
race experiment less dependent on arranging a clean bus immediately after
arming.

The practical workflow is: program the trigger once, let the tested unrelated
I2C traffic pass, then create a peripheral input event during a chosen register
read. The bus keeps running. The driver check asks whether that event is lost,
left pending with the mutex held, or delivered by the repaired handler.

The fair comparison does not establish a capability advantage over Tempo.
Both implementations pass the 112-case recognition experiment. Our tested
image is smaller; Tempo responds faster. Keep the practical improvement and
the unfavorable comparative result together.

## What the frozen experiment tested

The [plan](../../../experiments/robust_trigger/plan.json) was saved before implementing
either candidate. Seven conditions cover an idle control, a different device,
a different register, an address NACK, a pointer NACK, STOP after the address
ACK, and a repeated START to a different device. The complete unrelated reads
include data that resembles the target address and pointer. The matrix also
varies the recipe, bus cadence, input phase and whether a target follows.

Every target must cause exactly one event inside the specified data-edge
window. Every absent-target control must remain quiet. The independent audit
decodes the resolved public wires and checks the loaded image, host controls,
reset, pin ownership and raw evidence consistency. Neither compiler receives
the test prefix or expected outcome.

The following measurements belong to that recognition stage:

| Measured property | Our tested program | Tempo tested program |
| --- | ---: | ---: |
| Recognition cases passing | 112 / 112 | 112 / 112 |
| Engines used | 1 | 2 |
| Instructions | 61 × 16 bits | (12 + 57) × 24 bits |
| Instruction storage used | 976 bits | 1,656 bits |
| Unused instruction words | 3 | 52 in engine 0; 7 in engine 1 |
| Simulated project clock | 20 MHz | 50 MHz |
| Selected falling edge to event | 225–250 ns | 125–130 ns |

Our candidate uses about 41% fewer instruction bits than this Tempo candidate.
This compares the actual loaded programs, not minimum possible programs,
fabricated area, energy, developer time or overall value. Our candidate also
leaves less room for additional instructions. Tempo was allowed
both engines, its existing assembler and shared events. Its START/STOP monitor
is a capable recovery implementation. Recovery itself is established practice;
[Loom also includes recovery firmware](https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/firmware/i2c_slave_eeprom.loom).

## Practical driver check

Both implementations passed all 84 corrected native cases: seven prefixes,
three historical driver revisions, two bus cadences and two actual clock
phases. Each run includes 336 independently decoded register reads. Every
paired driver outcome matches:

| Handler | Cases per engine | Delivered events | Final IRQ and mutex | Register reads |
| --- | ---: | ---: | --- | ---: |
| Original | 28 | 0 | IRQ cleared; mutex unlocked | 5 |
| Intermediate fix | 28 | 0 | IRQ pending; mutex held | 1 |
| Complete fix | 28 | 1 | IRQ cleared; mutex unlocked | 6 across two calls |

These are expected diagnostic outcomes of the historical code. The trigger
reproduces a lost event, distinguishes an incomplete repair, and confirms the
complete repair in this bounded fixture. This is a practical application,
with equal observed capability on both engines. In this native stage, digital
event latency is 200–225 ns for ours and 120–135 ns for Tempo at the same
respective project clocks used above.

Review caught a phase-coverage defect in the first native fixture: the prefix
and native-controller offsets were added twice. The first runs and their
provisional functional audits remain preserved, but do not qualify the two
requested phases. The corrected scheduler uses a fixed clock epoch. The
strengthened observer checks actual decoded wire edges, and both complete
84-case matrices were rerun. Neither firmware nor expected driver outcome
was changed to obtain the final result.

The fixture has an explicit boundary: prescribed wire levels supply the
intervening traffic while the preconstructed MCP peer is disconnected from
the bus. The peer then connects at idle, with its state unchanged. The chip
stays armed throughout. Thereafter the unchanged historical C handlers,
controller and bounded MCP peer exchange actual simulated transactions.
The peer does not generate the unrelated-address or NACK-prefix responses.

## Evidence and reproduction

The [experiment README](../../../experiments/robust_trigger/README.md) gives the
recipe, scope and reproduction commands. The
[result receipt](../../../results/robust_trigger.json) binds the final reports and
source identities. Successful qualification outputs are
in `build/robust-trigger-ours-03` and `build/robust-trigger-tempo-qual-03`;
the independent receipts are in `build/robust-trigger-independent-03`.
The full raw CSV, loaded words, RTL snapshots and exact local runtime identity
are retained. Corrected native outputs are in
`build/robust-trigger-native-ours-02` and `build/robust-trigger-native-tempo-02`;
their independent audits and paired-outcome comparison are in
`build/robust-trigger-independent-native-02`. Nine deliberately corrupted
qualification records and 26 native records were rejected, including a false
phase label that otherwise preserves consistent prefix timing and outcomes.
The three native handler executables are byte-identical across both engines.

The public competitor inputs are pinned to
[Tempo revision 65e0a742](https://github.com/satyaammu93/jane-street-asic-2026/tree/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator),
with their license. A fresh source download and runtime-binding replay produced
byte-identical firmware, stimuli, generated benches and observations. These
replays are not counted as additional unique cases. Two Docker image-tag
preflight failures are retained; neither executed a simulation.

Qualification launcher portability changes were separately checked to preserve
the generated programs, benches and compile commands. The corrected native
runs exercised the portable launcher. Its final license-header change leaves
the parsed Python unchanged; the executed source snapshot is retained.

## What this result supports

This is a bounded single-controller digital experiment: one declared prefix
followed by the target or an idle ending. It does not qualify arbitrary bus
streams, mid-byte aborts, arbitration or every possible recipe. Our one-shot
program emits a rising P2 event and has a 52.416 ms watchdog measured from
initialization. It does not stay armed indefinitely.

No production RTL, existing reviewer package or previous evidence is changed.
The completion check preserves all 757 preexisting files recorded before this
experiment, along with the original Git HEAD and index.
The new firmware is validated against RTL here; the previous routed replay
belongs to the original program and has not been relabeled as a run of this
one. This work adds no SDF, analog or manufactured-silicon evidence.

The predeclared superiority test had a clear falsifier: if capable Tempo
firmware also passed, this experiment would not establish greater capability
or reliability. Tempo passed. The contribution is therefore a useful firmware
and application improvement with a measured storage/latency tradeoff, not a
demonstration that this project is better than GitHub alternatives in general.
