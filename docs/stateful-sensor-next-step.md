# Next engineering milestone: a stateful sensor demonstration

September 23, 2026. **Choose a bounded TMP117 temperature-sensor workload.**
Build and compare it before proposing another chip mechanism. We supply the
controller, reference model, programs and tests; the first milestone needs no
external engineer, purchased board or third-party firmware investigation.
This is the selected next task, not a completed implementation or originality
claim. The [serial-origin result](engineering-direction-review.md) stands.

## Why this target

The [TI TMP117 datasheet, Rev. D](https://www.ti.com/lit/ds/symlink/tmp117.pdf),
sections 7.4.3 and 7.6.2–7.6.3, supplies a concrete digital contract: a one-shot
conversion finishes autonomously, stores a 16-bit result, sets Data_Ready and
returns to shutdown. Reading configuration or temperature clears Data_Ready.
The ALERT pin can reflect that flag. Our subset excludes EEPROM, averaging,
thermal-limit alerts, continuous conversion and analog temperature accuracy.
Preloaded values stand in for the analog measurement.

Our existing [core](programmable-io.md) has no general data-register bank or
readable independent timer. WAITPIN stalls instructions. LIMIT runs
independently, but expiration faults and releases outputs. Existing serial
examples therefore do not demonstrate the selected sensor behavior. This is
an implementation gap, not a proof that no clever 64-word polling program can
meet the workload. Give such a program a fair opportunity.

## First deliverable

Build a small executable reference and our own controller at the transaction
level. Define the modeled state transitions before attempting pin-level
firmware. The demonstration should be easy to explain:

1. The controller configures one measurement and continues using I2C.
2. It holds SCL low across the completion deadline. ALERT still changes at
   the scheduled time; device progress is independent of bus progress.
3. After the bus resumes, the controller reads status and the new temperature.
4. A deliberately faulty controller reads status twice and waits for the
   second result to say ready. It misses the read-cleared event. A corrected
   controller consumes the first result and completes.

The faulty controller is a constructed demonstration, not a claimed field bug.
Its failure illustrates why a static register-value stub is an inadequate
reference for this workload. It does not establish novelty.

Initial pin-level target after the reference passes: 20 MHz core, 100 kHz I2C,
P0 SDA, P1 SCL, P2 ALERT and P3 unused. Host configuration is allowed before a
run. Do not make correctness depend on a desktop host reacting to individual
bus bytes. Ordinary local MCU assistance remains a legitimate comparator.
Report simulated timing separately from pad or physical-device evidence.

## Small experiment and stopping criteria

Use distinct old/new temperature words. Check idle completion, completion
during a stalled transaction, and status reads before and after completion.
Move the modeled completion through offsets of -2, -1, 0, +1 and +2 core
clocks relative to the reference's read event. Document the read snapshot,
read-clear and simultaneous-event ordering rules. Do not imply the datasheet
specifies an exact internal clock edge or aborted-read behavior that it does
not establish. Exercise both event orders at coincidence as explicit emulator
policies; any conclusion depending on one order must be labeled accordingly.

Compare three routes on the same declared contract:

- The current core with its best bounded polling program, counting all program
  words, working state and protocol timing constraints.
- An ordinary I2C target plus register bank and timer. This is the strong
  conventional reference, not a straw-man full CPU or cycle-by-cycle trace.
- A programmable extension only if the first two implementations expose an
  exact useful opportunity. Do not build this third route by default.

Record which requirements pass, first counterexamples, implementation state,
program size and response timing. Count area only after synthesis; payload-bit
counts alone cannot establish a circuit advantage.

If the current core already satisfies the contract, preserve that useful
demonstration and reject the claimed need for an extension. If ordinary
register/timer support is sufficient, call it ordinary support. A contribution
would need a separately substantiated benefit in programmable reuse, size,
timing or verification; emulating this sensor alone does not prove originality.

The immediate success criterion is a reproducible controller-to-sensor
simulation and an evidence-backed capability comparison. New ASIC hardware
and any competition claim come after that result. Keep all existing RTL and
the five unrelated I2C files intact during this first experiment.
