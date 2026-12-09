# Current-core sensor integration

Follow-up: [full lifecycle baseline and integration limits](../peripherals/tmp117-lifecycle-review.md)
adds the synthesized conventional comparator, a concrete trigger/read
construction and a hypothetical timer-attachment race falsifier. The
pre-armed program below remains valid within its original scope.

September 24, 2026. **A repeated-service reader now fits 64 words, and a
separate 63-word image implements a pre-armed ready/read-clear event.** These
are executable programs for the existing core. The complete trigger,
conversion timer, old/new result and read-clear lifecycle remains unfinished.

This advances the [earlier pin investigation](tmp117-pin-review.md), whose
72-word checked construction was explicitly not a capacity lower bound.
The prior reports remain intact. No core RTL, opcode or compiler changed.

## Checked repeated reads

The [compact program](../../../experiments/tmp117_isa_compact.py) shares one transmit
loop between both bytes and uses the existing RX register to encode both
pointer and byte phase. It validates the pointer's seven zero prefix bits
directly from SDA, avoiding a second full-byte comparison. The public START
already clears output enables, so another DIR0 instruction is unnecessary.

The 64-word image checks address, pointer and controller ACK/NACK polarity,
then resumes a START scanner. That scanner checks SCL after SDA falls so
ordinary STOP preparation does not become a false START. It accepts repeated
START or STOP between pointer selection and read addressing. Each new read
must select its pointer again; direct reads after earlier completed reads
are outside this construction. The old explicit STOP/HALT tail has been
replaced by resumed START scanning, not compressed into an identical halt
contract. A bounded version that halts after NACK takes 62 words.

The [model report](../../../results/tmp117_isa_compact.json) passes 30 valid cases,
including repeated reads and two 311,000-clock low-phase stalls. All 254
unsupported pointer bytes and all 127 wrong write addresses are rejected.
First-byte NACK and second-byte ACK deliberately fault in this strict image.
These faults release outputs and require a public restart for later service.

## Actual read-clear behavior in 63 words

The [predeclared experiment contract](../peripherals/tmp117-read-clear-contract.md) deliberately
starts with a conversion already completed. The
[read-clear image](../../../experiments/tmp117_read_clear.py) initially asserts ALERT.
A configuration read returns `0x2404`, consumes ready, and releases ALERT;
the next configuration read returns `0x0404`. Reading temperature consumes
the event too. Temperature is the fixed word `0x0c04` throughout.

ALERT's open-drain enable retains ready. The program reads it through the
normal synchronized input path before releasing it. No fourth pin, added
register or host callback supplies state. The first byte is selected before
being shifted out, so clearing the event does not corrupt its returned value.

The 63-word fit has two material specializations:

- Temperature and configuration share low byte `0x04`. This is a chosen
  fixture value; fitting arbitrary temperature words is not established.
- Since the low byte no longer depends on the pointer, shifting a known-high
  SCL sample into RX merges the two first-byte states into `0x91`. A second
  ACK produces a different value and is rejected with one comparison.

Unlike the strict static reader, NACK after the first byte is a legal short
read. It leaves ready consumed and permits a later pointer/read pair. This
matches the ordinary pin target's declared abort policy. An ACK requesting
a third byte faults and releases the core.

The [read-clear model report](../../../results/tmp117_read_clear.json) passes 14
sequences against the separately resolved conventional pin target, including
both pointer orders, STOP-separated selection, early NACK, and long SCL-low
stalls. Four additional controller runs use sampled core pins for decisions:
both corrected controllers finish; both deliberately faulty controllers
discard the ready-bearing first read and time out after three polling rounds.
This is our constructed controller error, not a third-party firmware defect.

Replacing the ready-clear instruction with a no-op returns `0x2404` twice;
the conventional comparison rejects it. Thus the demonstration depends on
the state transition, not merely returning plausible sensor bytes. The
ordinary comparator also implements this behavior, so this control does not
establish an advantage over a competent conventional target.

ALERT release occurs six core clocks after the physical read-address ACK
edge in the integer-phase model. The comparator consumes ready at two clocks.
This satisfies the experiment's explicit two-to-eight-clock release window;
the two implementations are not cycle-identical. No concurrent completion
race is exercised because the event is already ready before bus traffic.

## Independent RTL replay

All nine cases in the [RTL report](../../../results/tmp117_compact_replay.json) pass:
15 transactions and 459,881 core clocks, taking 38.838 seconds locally. The
[cocotb controller](../../../test/test_tmp117_compact_replay.py) loads the saved words
through the public interface, samples resolved pins and public status, and
uses fixed protocol expectations. It imports no ISA interpreter and performs
no host service after the initial start.

The replay checks the 64-word reader's repeated service and rejected address,
pointer and ACK controls. For the 63-word image it confirms configuration
`2404` then `0404`, temperature-first consumption, short-read recovery,
third-byte rejection, and a 311,000-clock SCL-low stall. At the test harness's
ordinary half-clock external phase, ALERT releases 6.5 clocks after the
physical read-address ACK rise, within the predeclared window. This phase
and the model's integer phase are separate timing observations.

These are RTL simulations, not measurements of silicon or proof of arbitrary
asynchronous timing. The full-duration timer probe below has no RTL replay.

## Full-duration timer counterexample

A separate [57-word probe](../../../experiments/tmp117_long_timer_probe.py) captures
unframed serial input while asserting ALERT at clock 310,000, or 15.5 ms at
20 MHz. COUNT handles 253 polling iterations; TX supplies an eight-step unary
prescaler through a dedicated P3 output/input feedback pin. The program
balances its polling paths and continues reception after the deadline.

The [timer report](../../../results/tmp117_long_timer_probe.json) passes 12 nominal,
two stalled and two static-input cases. Its timing mutation asserts at
309,763 and is rejected. A 100 kHz counterexample receives only 521 of 1,700
bits, despite meeting the deadline. Its supported test rate is 50 kHz and
the four phases are representatives, not an exhaustive timing proof.

This is model evidence only. It reserves TX and P3, has no I2C framing or
reply path, and cannot simply be joined to the read-clear image. It prevents
us from arguing that a realistic-duration deadline by itself requires a new
hardware timer. The core already has an independent watchdog as well; that
watchdog faults and releases every output on expiry, which is different from
completing a conversion while continuing I2C service.

## Decision

Retain both working images and the timer counterexample. The outstanding
integration problem is one autonomous program combining trigger receipt,
ongoing addressed reads, a conversion deadline and a new result. There is
still no instruction-count impossibility proof or demonstrated need for an
ISA change. Any proposed hardware extension must beat a conventional solution
on a declared practical metric with all required state and frontends counted.

These are engineering results, not an established originality claim or a
prediction of competition selection. They make the register-side-effect demo
concrete and remove two unsupported arguments for new hardware: the earlier
72-word construction and the short duration of the original timer probe.

Reproduce model reports from the repository root:

```sh
python3 -m experiments.tmp117_isa_compact
python3 -m experiments.tmp117_read_clear
python3 -m experiments.tmp117_long_timer_probe
.venv/bin/python tools/check_tmp117_compact_replay.py --read-clear-report results/tmp117_read_clear.json
```

Reports record their source hashes. Existing sources and the five unrelated
working files are preserved.
