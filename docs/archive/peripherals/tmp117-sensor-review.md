# Stateful sensor experiment

September 23, 2026. **The first controller/sensor simulation works. Ordinary
register-and-timer logic satisfies its contract; the current core also supports
a useful bounded polling example without new hardware.** This establishes a
concrete workload, not a new architecture or a complete TMP117 emulator.

The [selected target](../../stateful-sensor-next-step.md) and
[execution contract](../../tmp117-experiment-contract.md) define the scope. We wrote
both sides of the demonstration and made no hardware purchases or use of
third-party firmware. Core RTL, compiler and unrelated I2C work are unchanged.

## What the demonstration does

The restricted sensor accepts a one-shot configuration, completes a scheduled
measurement, exposes a ready flag and ALERT, and clears ready on a register
read. The actual device behaviors motivating this subset are in the
[TI TMP117 datasheet, sections 7.4.3 and 7.6.2–7.6.3](https://www.ti.com/lit/ds/symlink/tmp117.pdf).
We supply digital temperature words and start from a preconfigured state.
Word reads are atomic model events; their exact relation to conversion
completion is an explicit emulator policy. This is not a physical-device
characterization or an I2C pin-level implementation.

One illustrative run uses old/new words `0c80` and `0c81`:

| Core clock | Event | Device result |
| --- | --- | --- |
| 0 | Configure one-shot | Conversion starts; ready is clear. |
| 309,000 | Mark bus stalled with SCL low | Register transactions cannot complete. |
| 310,000 | Conversion completes | New result becomes available; ready sets and active-low ALERT asserts while SCL remains low. |
| 316,000 | Release bus | The unread ready event remains pending. |
| 316,001 | Read configuration | Returns `2404`, including ready; the read clears ready and releases ALERT. |
| 326,001 | Correct controller reads temperature | Returns `0c81` and completes. |
| 326,001 | Faulty controller instead rereads configuration | Returns `0404`; its discarded first read already acknowledged the event. It eventually times out. |

The last two rows are alternate runs. The faulty controller is our constructed
double-read mistake, not a discovered field defect. It demonstrates why the
device's state transitions matter to a test. Diagnostic tracing itself issues
no extra reads; the extra read is explicitly part of the faulty controller.

## Reference and conventional implementation

The [reference](../../../experiments/tmp117_reference.py) schedules an absolute
completion deadline. The separately implemented
[conventional comparator](../../../experiments/tmp117_conventional.py) uses a
remaining-time counter and ordinary result/status registers. Neither imports
the other's update logic. Both see the same timestamped operations, and the
gate compares returned values, modeled state and event logs after each call.
Independent expected-value checks supplement their agreement.

The [gate report](../../../results/tmp117_sensor_gate.json) records:

- **80 boundary cases:** four old/new word pairs, both registers, five offsets
  around completion and both simultaneous-event orderings.
- **32 lifecycle cases:** idle/stalled bus, both ALERT polarities, both event
  orderings and all four word pairs. Completion remains at clock 310,000.
- **96 controller runs:** all 48 corrected runs complete. Of the 48 faulty
  runs, 28 time out and 20 complete. When completion falls between the two
  reads, the faulty controller can observe it on the second read; we preserve
  these successes rather than claiming a universal failure.
- **1,282 matching operation checks**, plus controls for shutdown cancellation,
  exact-deadline rearming, preserved unread ready state, disabled ready output
  and rejection of invalid calls without mutation.

At the exact read/completion coincidence, completion-first and read-first
produce different first-read results as intended. Correct-controller progress
does not depend on choosing one. No claim is made about the physical chip's
internal ordering at this granularity.

The comparator's analytical inventory is **55 logical payload bits** for
result, preloaded next result, countdown and control flags. It excludes the
I2C frontend, event history, harness clock, fixed timer reload, readout and
implementation logic. It is neither a synthesis result nor a total chip cost.
The modeled 310,000-clock deadline is 15.5 ms at 20 MHz. The 10,000-clock
spacing between word events is a harness choice, not measured I2C timing.

## What the existing core can already do

An initial concern was that WAITPIN prevents autonomous device progress.
That is true of a program which blocks there, but it is not a general core
limitation. The [actual-ISA polling probe](../../../experiments/tmp117_core_probe.py)
uses 42 of the 64 words. It balances its branch paths to 12 clocks, keeps
previous SCL state in its program position, shifts received data into RX and
uses COUNT to schedule an active-low ALERT output.

The [probe report](../../../results/tmp117_core_probe.json) passes **826 cases**:
800 data/phase combinations, 24 extended-low cases and two static-line cases.
It asserts ALERT at clock 3,065 in all cases. Serial cases capture all 32 input
bits once each and continue receiving after ALERT. No host callbacks or new
core state are used. The observed capture-latency range is 3–16.5 core clocks
for the tested waveforms.

Three negative controls expose its limits: a blocking WAITPIN misses the
deadline while SCL stays low; shortening one branch's padding makes ALERT
early; sufficiently narrow SCL pulses are missed. These are useful checks of
the timing test, not competitors used to dismiss the working polling program.

**The probe's deadline is only 153.25 microseconds.** It does not implement the
15.5 ms sensor deadline, START/address/ACK/STOP, a register pointer, 16-bit
register state or read-clear behavior. Its successful edge receiver must not
be described as a complete I2C target. Conversely, the missing implementation
is not proof that no complete 64-word program can work.

## Decision and remaining milestone

Keep this workload and its reproducible demonstration. Do not add an
independent-timer extension on the argument that WAITPIN alone makes it
necessary. The ordinary transaction-level comparator succeeds, and the
existing core already covers a useful part of the concurrency requirement.
There is no established originality or hardware-cost advantage here yet.

The next implementation milestone is a pin-level attempt covering the selected
sensor transactions and realistic conversion duration. Count its complete
program/state requirements and compare against a conventional I2C frontend
with registers and a timer. Only a measured, precise limitation or advantage
should motivate new hardware. Keep the first two models as independent
transaction-level oracles for that work.

Reproduce from the repository root:

```sh
python3 experiments/tmp117_sensor_gate.py
python3 -m experiments.tmp117_core_probe
```

Both reports include source hashes. This work does not validate analog timing,
metastability, a fabricated sensor, RTL execution of the probe or ASIC fit.
