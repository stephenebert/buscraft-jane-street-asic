# A failed sensor can still look like a temperature

Buscraft's 53-word MAX31855 program now supplies a real Linux driver and the
unchanged `iio_generic_buffer` example application. A deliberately fault-marked
frame is rejected by direct reads, preserved in raw buffered data, and displayed
as temperatures without a fault indication. This gives a developer a concrete
check before changing an application's acquisition mode: **where will sensor
failure be handled?**

The complete eight-profile run has verified acquisition integrity. Its original
prediction **does not fully pass**: seven profiles also expose an unexpected
ambient-temperature scale selection. That discrepancy remains in the audit;
we did not change the expected values to make the run green.

## From wire bytes to application output

The executed kernel, driver and example utility are pinned to
[Linux 5.13-rc1, `50bdc4d`](https://github.com/torvalds/linux/tree/50bdc4d44110acb5f45670227b16b9fbbaf08527).
A separate SPI-controller fixture carries each Linux request to the frozen
Buscraft RTL. Every returned byte comes from SO samples at the public pins.
The firmware and kernel driver do not consult the expected-results table.
Both temperature channels are enabled and the IIO timestamp is disabled,
giving four-byte scans.

For the open-thermocouple profile, Buscraft transmits `01 95 14 01`. D16 marks
a fault and D0 identifies an open input. Its temperature bits are deliberately
plausible test data, not valid measurements from a failed physical sensor.

| Observation in the same boot | Recorded result |
| --- | --- |
| Direct thermocouple and ambient reads | Both return `EINVAL` (`errno=22`). |
| Three raw IIO scans | All retain `01 95 14 01`, including both fault indications. |
| Three generic display rows | Each prints `25250.000000 80000.000000` in millidegrees Celsius, without a fault indicator. |
| Predicted display | `25250 / 20000`, without a fault indicator. The ambient value disagrees. |

The [driver's direct path](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/iio/temperature/maxim_thermocouple.c)
checks D16 before returning either temperature. Its trigger handler instead
pushes the four received bytes into the IIO buffer. The
[generic example](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/tools/iio/iio_generic_buffer.c)
shifts and masks the two temperature channels for display; it has no
MAX31855-specific fault decoder. **The raw interface retains the information.**
An application can interpret it, but should not assume that generic numerical
conversion carries direct-read error handling into the display.

## What the complete run established

The [plan and literal expectations](../experiments/max31855_linux/plan.md) were
recorded before execution. Eight separate QEMU boots cover positive, negative,
hot, cold and zero values, plus open, ground-short and supply-short profiles.
Each boot uses one fixed preloaded frame and performs eight reads.

| Check | Observed |
| --- | --- |
| SPI requests and responses | 64 complete reads; every adapter reply matches 32 observed SO bits. |
| Direct results | 16 results: 10 expected raw values and 6 expected `EINVAL` fault rejections. |
| Raw buffered acquisition | 24 exact four-byte scans, including 9 fault scans retaining their flags. |
| Generic application output | 24 rows, including 9 fault rows without fault indicators. |
| Numerical prediction | Thermocouple values agree; ambient values disagree in 7 profiles, comprising 21 rows. Zero agrees. |
| Concurrent UART | 208 complete UART byte frames, alternating `B` and `C`, decoded from the public pins. |
| Circuit and execution identity | Frozen RTL hashes, program images, source snapshots, kernel/utility binaries and transfer counts checked. |

The local full audit records `execution_integrity=true`, `prediction_matched=false`
and `passed=false`, with seven `generic_values` discrepancies. The sensor's
earlier [firmware qualification](max31855-feasibility.md) remains a separate,
passing result. That first stage includes paired isolated-UART comparisons;
this Linux stage independently decodes UART during SPI execution without
adding another isolated comparison.

## Why the ambient number was four times too large

The running driver exports `in_temp_scale=250` and
`in_temp_ambient_scale=62.500000`. Our prediction applied the channel-specific
ambient scale. The pinned
[`iioutils_get_param_float` helper](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/tools/iio/iio_utils.c)
accepts either the channel-specific filename or the generic filename and stops
at the first match returned by `readdir`. It does not prefer the specific name.

A separate **post-observation, 10-case diagnostic** compiled that unmodified
helper and recorded actual directory listings. On `/tmp`, both creation orders
listed the generic name first and selected 250. On `/dev/shm`, the two creation
orders produced both actual matching orders: ambient-first selected 62.5;
generic-first selected 250. Specific-only, generic-only and absent-file controls
behaved as expected. No directory iterator was mocked or reordered.

Thus raw ambient value 320 converts to either **20,000 or 80,000 m°C** according
to the actual lookup order. This demonstrates the helper's order dependence
and explains the observed factor of four. The original Linux prediction is
still false; the diagnostic is additional evidence, not a revised expectation
or an upstream fix.

## The fixture also needed a repair

The first smoke attempt and first full attempt stopped before completing the
generic application's scans. Reading `buffer0/enable=1` was insufficient as a
readiness test: in this pinned kernel, buffer-list membership can become visible
before trigger attachment finishes. An early trigger can therefore be missed.
The [buffer implementation](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/iio/industrialio-buffer.c)
serializes an enable write with the device mutex.

The repaired guest follows the enabled-state read with a same-value enable
write. That write waits behind the application's original enable operation,
then returns without changing configuration. The guest checks the state again
before triggering. All eight final boots record this barrier and complete their
three application scans. The driver, official utility, sensor firmware and
original predictions are unchanged; failed attempts remain in the evidence.
The pinned example normally returns status 1 after a successful final `poll`;
the audit also requires the actual rows, clean exit and completed transfers.

## Reproduce or inspect

The [experiment README](../experiments/max31855_linux/README.md) gives fresh
kernel-build and execution commands. The recorded kernel and fixture were built
for this experiment in an existing local ARM64 runtime; the runtime itself was
cached. That original run was not a fresh dependency installation. The separate
[clean reproduction](max31855-clean-reproduction.md) records the later checkout,
dependency rebuild, full execution and comparison, without replacing this run.

The original `max31855_linux_evidence.tar.gz` archive is separate
from this checkout. The [result index](../results/max31855_linux.json) and
[restoration receipt](../results/max31855_linux_verification.json) bind the
observations, original predictions, source snapshots and scale diagnostic.
To re-audit the saved observations without QEMU:

```sh
mkdir -p build/max31855-linux-restored
tar -xzf results/max31855_linux_evidence.tar.gz -C build/max31855-linux-restored
python3 -I -B build/max31855-linux-restored/max31855-linux-evidence/full/source/experiments/max31855_linux/audit.py \
  --input build/max31855-linux-restored/max31855-linux-evidence/full \
  --observations-only --output build/max31855-linux-restored-audit.json
```

**Exit 1 is expected for this retained result.** Inspect the JSON: acquisition
integrity is true, numerical prediction agreement is false, with the seven
documented discrepancies. This command restores observations; it neither
executes Linux/RTL nor verifies excluded kernel binaries. The original local
audit separately checked those binary bytes.

## Limits

The [later driver at `58161ead`](https://github.com/torvalds/linux/blob/58161ead29e50d70a317ea26b472e0c7508e69da/drivers/iio/temperature/maxim_thermocouple.c)
and [utility sources](https://github.com/torvalds/linux/blob/58161ead29e50d70a317ea26b472e0c7508e69da/tools/iio/iio_utils.c)
were inspected and retained. They were **not executed**. This study establishes
the behavior of the pinned 5.13-rc1 setup; it does not establish a current Linux
defect, a newly discovered bug, universal application behavior or superiority.

The 53-word sensor program leaves 75 words free on its engine and runs beside
a 20-word UART program. It is constant-frame firmware under the existing
156.25 kHz, mode-0, exclusive-bus timing contract. Core time freezes during
QEMU/IPC waits; the bridge does not model real host-controller latency. There
is no conversion model, dynamic physical fault, SDF delay, board test or silicon
measurement. A continuous UART waveform in simulated time is not a claim about
wall-clock continuity during the Linux session.

The private engineering repository holds this supplement and its separate
clean reproduction in the [October 17 review package](https://github.com/stephenebert/buscraft/releases/tag/buscraft-review-2026-10-17).
See the [migration records](../results/build7/README.md#migration-records) for the 50 MHz reruns.
