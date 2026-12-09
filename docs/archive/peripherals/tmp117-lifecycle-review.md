# Full lifecycle baseline and integration limits

September 24, 2026. The complete selected sensor lifecycle now has a
synthesizable, conventional implementation. The 64-word programmable core
still has no complete implementation of that lifecycle. Preserve that
distinction: the new circuit is a separate experimental comparator, not an
added peripheral in the competition chip.

## Conventional implementation

The [RTL comparator](../../../experiments/rtl/tmp117_conventional_target.v) uses an
I2C finite-state machine, registers and an independent countdown. It receives
a one-shot trigger, serves reads while busy, finishes after 310,000 clocks
even during a bus stall, stores the next result, asserts ready/ALERT, and
clears ready on a register read. A 16-bit snapshot keeps a returned word
coherent if conversion completes between its two bytes.

The [contract](tmp117-conventional-rtl-contract.md) fixes simultaneous-event
ordering: completion happens before a read on the same synchronized ACK
edge. The snapshot consequently includes that completed result and ready
event, and the read consumes ready on that edge. Completion after the read
belongs to a later observation and remains pending. These are explicit
emulator semantics, not a claim about undocumented physical TMP117 internals.

Initial/next result and conversion duration are writable through a small
disabled-only setup interface. Their storage and decoder are included in the
mapped circuit. The setup interface is parallel and experimental; it is not
a production-chip pin allocation or the existing chip's host loader.

The [independent RTL gate](../../../results/tmp117_conventional_rtl.json) passes
**15 cases across 3,970,601 core clocks**, taking 8.415 seconds locally. It checks
controller-driven pins and exact expected event times without importing a
Python sensor or ISA model. It exercises idle/stalled completion, pre- and
post-completion reads, snapshot offsets -2 through +2, a completion/read tie,
completion during a returned word, malformed/partial writes, short reads and
unsupported read extension. Additional controls exercise writable setup,
active-high ALERT and disabled Data_Ready routing. Main tests use `0000` to
`f380`; a runtime-configured case uses `1234` to `abcd`.

Independent review found and corrected a setup-boundary defect: writing the
initial temperature on the last disabled clock could leave the current result
one update behind when enable rose immediately afterward. The fixed path
forwards the accepted setup data to the current result on that same clock.
A directed test covers enabling on the next clock without an idle gap.

The [mapping report](../../../results/tmp117_conventional_area.json) charges the
frontend, synchronizers, setup state, current result, countdown, ready/ALERT
and response snapshot. It checks that the named runtime storage survives as
flip-flop outputs. Pads, serial host transport, clock distribution, placement
and routing are excluded. This is a fixed protocol implementation with
configurable values, not a general programmable emulator. Its area must not
be presented as an equivalent replacement for the multiprotocol core.

The final circuit maps to **777 standard cells, including 153 flip-flops,
with 13,073.886 square micrometers of summed cell area** in the pinned IHP
CMOS5L library. The six explicitly checked runtime-state groups retain 102
distinct bits. This is synthesis only: no mapped-netlist equivalence or
replay, routed fit, timing closure or power result is claimed. Busy-retrigger
and shutdown/deadline races are supported by inspection but are not directly
covered by this bounded gate.

## Existing-core attempt

The [integration construction](../../../experiments/tmp117_lifecycle_attempt.py)
inserts a shared configuration receive/ACK path into the actual 63-word
read-clear construction. It takes **90 words**, a net addition of 27. The
normal assembler rejects it before execution; the experiment never invents
a wider PC or executes the oversized image.

Even that construction assumes a startup-only trigger, uses P3 as state and
marks ready immediately. It has no conversion delay, changed result, general
retrigger or full abort recovery. Its failure therefore settles only this
construction. Neither summing separate routines nor this 90-word image proves
that every program must exceed capacity.

A separately executable 57-word trigger checker validates `90 01 0c 04` in
order with a shared ACK routine. Eight valid cases and seven rejection/order
controls pass in the [model report](../../../results/tmp117_lifecycle_attempt.json).
It acknowledges receipt; it does not perform a sensor conversion. Further
isolated framing optimizations are no longer the useful next milestone.

## A small experiment rejects the naive timer attachment

The [event-race experiment](../../../experiments/tmp117_event_race.py) tests one
specific hypothetical integration: start the existing reader with ready clear,
then let an independent completion set its ALERT output-enable bit. The normal
instruction stream can subsequently clear that same bit. There is no such
autonomous timer action in the production core: this is an explicit model
injection used to falsify that proposed attachment, not new hardware evidence.

Inputs are resolved from the pre-edge output state before injection. The
output event consequently takes three clocks to reach an instruction through
pad feedback and the synchronizer. A same-edge instruction clear has the
declared priority over the injected set. Only the READY bit is compared with
an independent event oracle; busy bits and changed temperature are excluded.

Two fresh status reads expose the failure. Completion offsets below are
relative to the first physical read-address ACK rising edge:

| Completion offset | Atomic oracle's two READY bits | Proposed attachment |
| --- | --- | --- |
| 0 or +1 clocks | 1, 0 | 1, 0 |
| +2 clocks, exactly at the declared snapshot | 1, 0 | **0, 0: lost** |
| +3 through +5 clocks, after that snapshot | 0, 1 | **0, 0: lost** |
| +6 through +8 clocks | 0, 1 | 0, 1 |

At offset +2, the physical ACK is clock 5,932 and completion is 5,934.
The conditional branch at 5,936 still sees the old, inactive ALERT. The clear
at 5,937 then erases the event. Both reads return `0x0404`. Events after the
declared snapshot can be lost too, rather than surviving for the next read.

All nine offsets and three early/late/pre-armed controls execute in the
[recorded report](../../../results/tmp117_event_race.json), with 237,984 core clocks
and instruction traces. Its `passed` field means the predicted failures and
passing controls were reproduced. It does **not** mean the proposed timer
attachment passed the sensor contract. No event mode, opcode, core RTL or
extra register was implemented by this experiment.

This rejects attaching an asynchronous pin update to the current software
clear without explicit snapshot/consume semantics. It does not invalidate
the existing pre-armed demonstration or every possible timer architecture.

## Originality challenge

The broad claim that timed peripheral events or safe read-clear behavior are
new is rejected. Primary sources checked September 24 include:

- [Renode's peripheral modeling guide](https://renode.readthedocs.io/en/latest/advanced/writing-peripherals.html#register-modeling-guidelines)
  provides read-clear fields and callbacks, and warns that extra bus accesses
  can unintentionally invoke register side effects.
- [QEMU's register implementation](https://raw.githubusercontent.com/qemu/qemu/master/hw/core/register.c)
  captures a read's return value, clears the selected backing bits, and then
  returns the captured value. Snapshot-and-consume is ordinary implementation.
- [OpenTitan's register generator](https://opentitan.org/book/util/reggen/index.html#simultaneous-sw-and-hw-access)
  documents read-clear strobes and the precedence of simultaneous hardware
  and software updates, including event-loss risks in feedback logic. That
  policy is specific to the register operation; it is not a universal rule
  that a hardware set must win every collision.

These sources do not prove that an identical small protocol-emulator ASIC
exists. They do establish that the underlying register semantics and the
need to handle simultaneous updates are known. A useful specialized
implementation could still contribute something, but its reusable benefit
and cost must be measured rather than inferred from a passing sensor demo.

## Engineering decision

Keep the conventional circuit as the complete workload and measured cost
baseline. Keep the working 63-word pre-armed image within its original scope.
Do not add a timer to the production core merely to complete this example:
the remaining problem includes response snapshots, event consumption,
persistent results and program capacity, not just elapsed-time counting.

Any next architecture experiment must implement the full lifecycle and compare
with ordinary register/timer support, including all storage, frontend logic,
setup transport and instruction-memory growth. Require a specific reusable
advantage before treating it as a contribution for the competition. At this
point, an original advantage and selection prospects remain unestablished.

Reproduce from the repository root:

```sh
python3 -m experiments.tmp117_lifecycle_attempt
python3 -m experiments.tmp117_event_race
.venv/bin/python tools/check_tmp117_conventional_rtl.py
python3 tools/measure_tmp117_conventional.py
```

The area runner requires a passing RTL gate that matches the current source.
All production RTL and the five unrelated working files remain untouched.
