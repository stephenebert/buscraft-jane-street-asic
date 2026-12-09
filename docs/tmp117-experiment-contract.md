# TMP117 first experiment: executable policy

September 23, 2026. Recorded before running the experiment specified in
[the selected workload](stateful-sensor-next-step.md). This first gate is a
transaction-level model comparison, not a pin-level TMP117 implementation.

## Restricted interface

Each operation has an integer timestamp in 20 MHz core clocks. One operation
represents a completed register-word transaction, not individual I2C bits.
Reads atomically snapshot a complete word and clear ready afterward. A bus-low
marker prevents transactions from completing until the bus is released, but
does not stop conversion time. This marker does not implement I2C framing,
ACK/NACK, synchronizers or electrical timing.

Initial state is explicitly preconfigured shutdown, no averaging, active-low
data-ready output and a supplied prior temperature. This is not power-on-reset
emulation. Support temperature register 0 and configuration register 1, mode
bits 11:10, ready bit 13, polarity bit 3 and ready-output select bit 2. Other
configuration fields and addresses are rejected. Thermal flags are absent;
scored demonstrations use the data-ready output selection.

A configuration write commits at its supplied timestamp. One-shot schedules
one completion; shutdown cancels an outstanding conversion. Writes preserve
an already-set ready flag. Unsupported retriggering before completion is
rejected. Completion updates the result, sets ready and changes mode to
shutdown. Read-clear and completion at exactly the same timestamp have two
explicit policies: completion first, or read first. Configuration writes at
that timestamp always follow completion. These are emulator policies, not a
claim about an unspecified internal timing boundary in physical silicon.
Calls sharing a timestamp are processed in call order; a completion already
processed by an earlier call is never undone.

## Fixed cases

Use a nominal modeled conversion of 310,000 core clocks and four distinct
old/new word pairs: `0c80/0c81`, `0000/f380`, `f380/3200`, `3200/0000`.
For each pair, both event-order policies and both registers, complete the first
read at deadline offsets -2, -1, 0, +1 and +2 clocks: 80 boundary cases.
Then observe the settled state and perform follow-up reads to check one-shot
completion and clearing. Test idle and bus-stalled completion separately.

Our corrected controller checks its first status result and reads temperature
when ready. Our deliberately faulty controller discards the first status
result and checks a second read. Use a bounded four-iteration timeout and
10,000 core clocks between transaction events; this spacing is a harness
choice, not a modeled I2C transfer duration. Repeat the boundary starts and a
post-stall start. Before completion, the faulty controller may succeed if
completion occurs between its two reads; report those cases too. Its failure
is not assumed universal.

## Independent comparison and decisions

Compare an absolute-deadline reference with a separately implemented ordinary
countdown/register model. Require equal read results and complete modeled
state after every operation. Check unsupported requests fail without changing
state. The reference/controller gate writes `results/tmp117_sensor_gate.json`.

Separately execute actual words on the existing core: challenge a blocking
WAITPIN routine with a balanced polling implementation. Record what that
program really handles, its word count and timing. A partial polling success
must not be presented as a full sensor or ignored in order to justify a timer.

These models and probes can establish a useful workload and expose limitations
in particular implementations. They cannot establish a new architectural
mechanism, an all-program impossibility, or physical area/timing. No core RTL
change follows merely because a blocking wait misses an autonomous event.
