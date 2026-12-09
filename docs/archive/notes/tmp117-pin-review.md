# Pin-level sensor and current-core attempt

Follow-up: [current-core integration](tmp117-integration-review.md) now fits
checked repeated reads in 64 words and pre-armed read-clear in 63 words, with
independent RTL replay. The 72-word construction below is preserved historical
evidence, not the current best fit. Full conversion integration is still open.

September 23, 2026. **The conventional sensor now passes the selected pin
workload. Complete I2C transaction routines also run on the existing ISA, but
the complete stateful sensor has not been fitted into one 64-word program.**
The latter is an unfinished implementation, not an impossibility result.

The [wire contract](../peripherals/tmp117-pin-contract.md) fixes the snapshot and write-commit
events before the experiment. Chip RTL, the ISA/compiler and the unrelated
I2C files remain unchanged. No board purchase or third-party firmware is used.

## Complete conventional comparator

The [ordinary target](../../../experiments/tmp117_pin_target.py) combines an I2C
finite-state frontend with the previously checked countdown/register model.
Our [controller](../../../experiments/tmp117_pin_gate.py) sends and samples resolved
open-drain pins. Its decisions use the returned bytes, not target internals.
The checker independently derives register-event times from the controller's
ACK edges plus two synchronizer clocks, then compares with the separate
absolute-deadline reference. It is not a second independently written I2C
decoder; data, framing and ownership checks supply the pin-level evidence.

At 20 MHz core and nominal 100 kHz I2C, the
[report](../../../results/tmp117_pin_gate.json) passes:

- **32 controller runs:** all 16 corrected controllers finish with the new
  temperature; all 16 deliberately faulty double-read controllers time out.
  These start their decisive reads after completion, unlike the earlier
  transaction-level grid where the faulty controller sometimes succeeded.
- **40 read-boundary cases:** four old/new pairs, both registers and snapshot
  offsets -2, -1, 0, +1 and +2 clocks around completion.
- **Seven negative/abort controls:** wrong address, unsupported pointer or
  configuration, attempted temperature write, partial configuration followed
  by STOP, early NACK, and an extra configuration byte. They release/recover
  as specified by this subset.
- **One additional midword control:** conversion from `0000` to `f380` finishes
  around the first returned byte's ACK. Both bytes still come from the `0000`
  snapshot; a later read sees the new result. This audit follow-up supplements
  the predeclared small boundary grid.

Together these execute **26,148,969 core clocks**. The tests check ACKs,
16-bit byte order, final sensor state, target pin ownership, stable SDA during
SCL high, STOP release, ready clearing and ALERT traces. Conversion completes
310,000 clocks after the configuration commit, including while a real
transaction is paused with SCL low. Both STOP-separated pointer reads and
repeated-START pointer reads work.

This is a cycle-level Python comparator, not synthesizable RTL or our chip.
Its read-clear point is the declared synchronized read-address ACK edge;
physical TMP117 internals at that boundary are not established. Early NACK
therefore does not restore an already-consumed ready event. Configuration
validity is latched at data bit eight, before the ACK commit. Untested cases
include a STOP inserted mid-read without NACK, extended reads and retrigger
validity races. No complete TMP117 conformance or electrical claim follows.

## Concrete programs on the existing ISA

The [program constructions](../../../experiments/tmp117_isa_attempt.py) receive real
address/pointer traffic and transmit complete words through open-drain pins.
They use no host service after START, new opcodes or added working registers.
The [ISA report](../../../results/tmp117_isa_attempt.json) distinguishes their limits:

| Construction | Words | Implemented behavior | Important omissions |
| --- | --- | --- | --- |
| Checked single-pointer read | 63 | Address and compiled-pointer checks; repeated START; fixed 16-bit response; controller ACK/NACK checks; STOP observation | One compiled pointer/result; no sensor state or conversion |
| Bounded dual-pointer read | 63 | Both pointers in one image, each selecting its own compiled 16-bit word | Other pointers alias by their low bit; halts released after final NACK without checking STOP; no conversion/read-clear |
| Checked configuration receipt | 62 | Receives and validates `90 01 0c 04`, ACKs and observes STOP | Does not store configuration or begin a conversion |
| Dual-pointer read with pointer rejection and STOP observation | 72 | Fully recorded symbolic construction | Exceeds this core's 64 words; never executed using an enlarged or altered core |

The dual-pointer construction avoids simply duplicating receiver code: it
receives seven address bits, keeping the pointer's low bit in RX bit seven,
then tests R/W directly at the pin. The eighth address bit consequently does
not destroy the retained pointer. The two response bytes select their literal
values from that preserved bit. This is a concrete code-size optimization,
not an originality claim.

**80 valid framed model cases pass:** 48 checked single-pointer reads, 24
dual-pointer reads and eight configuration-receipt cases. Twenty-eight include
a 311,000-clock SCL stall. Five rejected-input controls fault and release; an
additional pointer-2 case explicitly demonstrates aliasing in the bounded
dual-pointer version. The stall results demonstrate retained transaction
state, not timed conversion or ALERT behavior.

The 100 kHz cases are the relevant initial workload. Additional symmetric
400 kHz model cases stress the ISA only: their 1.25-microsecond low phase is
shorter than the TMP117's specified minimum. They are not sensor-compliance
evidence. No model case establishes analog pad timing.

## RTL replay

**All seven representative RTL cases pass.** The
[independent cocotb controller](../../../test/test_tmp117_isa_replay.py) loads saved
executable words through the public host interface, drives new I2C traffic and
checks pins and public status. It imports no ISA interpreter and obtains its
expected bytes from fixed transaction contracts, not model observations.

The [RTL report](../../../results/tmp117_isa_replay.json) confirms dual-pointer reads
of `0c81` and `2404`, a checked single-pointer read across a 311,000-clock SCL
stall, checked configuration receipt, wrong-address and wrong-configuration
fault/release, and the deliberate pointer-2 alias limitation. ACKs, complete
words, controller ACK/NACK, final status and open-drain ownership all match.
The run took about 30 seconds and its source hashes remained unchanged.

This validates those bounded framing routines in unchanged RTL. It does not
validate a sensor conversion timer, read-clear state or ALERT implementation
on the core. The complete conventional sensor is not part of this RTL replay.

## Engineering decision

There is now a complete, reproducible conventional pin workload and concrete
working pieces on our core. The failed integrated construction has two precise
problems: checked framing already consumes nearly the available program
memory, and its byte loops use COUNT, which the earlier polling demonstration
uses for deadline scheduling. They cannot simply be pasted together. The
full old/new result state, ready/read-clear, ongoing transactions and realistic
autonomous deadline remain unimplemented in the core image.

The 72-word construction is not a minimum-size proof. Different dispatch,
program-position state or declared spare-pin state may compress it. Do not
sum separate routine sizes and present that as a hardware lower bound.

Preserve the conventional target as the integration oracle and the framed
programs as tested core capabilities. A proposed architecture change must
demonstrate the complete workload and count its storage, frontend and timing
costs against the conventional implementation. Passing these tests does not
establish originality, ASIC fit or selection prospects.

Reproduce from the repository root:

```sh
python3 experiments/tmp117_pin_gate.py
python3 -m experiments.tmp117_isa_attempt
.venv/bin/python tools/check_tmp117_isa_replay.py
```

Reports record source hashes. The previous transaction-level and polling
results remain valid within their original scopes.
