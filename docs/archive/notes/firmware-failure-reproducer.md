# Reproducing silent firmware failures

September 21, 2026. The programmable peripheral debugger is the selected project
direction. The Zephyr case is the first candidate demonstration, with an
[executed source regression](zephyr-i2c-regression.md). A complete firmware or
physical reproduction and an advantage over existing tools remain unverified.

## Problem and proposed result

A device occasionally stops responding or reboots without preserving enough
evidence to explain the failure. The proposed emulator supplies a repeatable
peripheral interaction, detects loss of firmware progress, and uses SWD to
collect the processor state needed to distinguish the cause. The same saved
test must exercise the original firmware and its correction.

The intended demonstration is: a permitted peripheral response exposes a
firmware failure; a recorded wire trace and processor state explain it; the
fixed firmware handles that same interaction. This would strengthen the current
seeded early-completion fixture. That fixture's completion GPIO already reveals
its defect to an ordinary logic analyzer, and its simulated target does not
execute the STM32 firmware.

## Concrete first target

[Zephyr issue 106871](https://github.com/zephyrproject-rtos/zephyr/issues/106871)
reports silent watchdog resets and interrupt storms in production STM32F405
systems. The [accepted fix](https://github.com/zephyrproject-rtos/zephyr/pull/106888),
merged as `30b22fc8885dc1e3b29785a1c9739f4e9c605ad1`, corrects interrupt teardown
after errors and a write-to-read repeated START transition.

The issue explicitly says its single-NACK reproduction instructions were based
on code analysis, not a controlled bench test. Therefore a deterministic NACK
reproduction is a hypothesis to test. The reported F405 is the preferred target;
reproduction on an F103 has not been established.

The first source experiment passes 200 checks against the original and all
three fixed revisions. It confirms conditional interrupt-suppression changes,
but an address NACK without TXE also quiesces in the old version. Completed
START/STOP events can clear a stale transmit flag. This rejects treating a
frozen-register loop as proof of a reachable permanent CPU freeze. See the
[source and hardware audit](zephyr-i2c-regression.md) before extending the fixture.

## Prior tools and the actual claim

[telos I2C Negative Tester](https://www.telos.info/p/hw/i2c-negative-tester/)
already supplies local scripts, detailed timing control, byte-position NACKs,
stretching and saved test cases. Legal adversarial timing is not a new function.
An ordinary programmable I/O fixture plus a debugger is also a credible complete
baseline. Neither tool needs to be purchased for the initial source experiment.

The candidate contribution is a compact, open, general-purpose implementation
that packages the external interaction and explanatory firmware-state check
into a reproducible regression. Its practical value must be measured. Generic
fuzzing, automatic shrinking and SWD access are not claimed inventions.

## Decisive experiment

1. Pin the authentic original and fixed driver sources and audit the specific
   controller-register and interrupt behavior needed to reproduce the failure.
2. Run original and fixed code under the same independently specified stimulus.
   Clearly distinguish an isolated C/register-model experiment from full target
   firmware execution and physical hardware.
3. Confirm the failure before requesting a debug halt. A preemptive halt could
   create or hide it. Avoid side-effectful diagnostic register reads.
4. Produce a single replayable case with a wire-level legality check, a progress
   verdict, and evidence of the interrupt state. Neither a timeout alone nor a
   preassigned modeled RAM value is an explanation.
5. Compare with an ordinary NACK test and debugger workflow. If a missing target
   alone reproduces everything equally conveniently, this is a regression case
   rather than a strong signature demonstration. Measure setup steps, repeated
   reproduction, evidence quality and program resources; do not invent scores.

Keep the UART/SPI/I2C core and existing tests. Do not expand the architecture
for this candidate before the source and behavior experiment succeeds. Failure
to establish a useful difference changes the demonstration, not the value of
the reusable core. No probability of competition selection is established.
