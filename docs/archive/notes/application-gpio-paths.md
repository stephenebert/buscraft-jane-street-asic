# GPIO events through the application interface

The expanded test found no new failure in the observed-edge candidate. All
**24 Linux/RTL boots qualified**, the candidate met **12 of 12 declared
requirements**, and **4,767 complete UART frames** matched their isolated
references. The earlier capture-only driver met 10 of 12 requirements. Its
missing event in both active-low, both-edge cases remains visible in the
results.

This closes a specific coverage gap. The [previous repair](both-edge-repair.md)
booted V2 only with normal polarity and both edges. Its active-low V2 and
single-edge behavior had compiled controls, but no real kernel-to-application
test. It also did not check V2 line identity and sequence fields. A correct
register read alone cannot establish those application behaviors.

## What the application received

Directions in this table are logical userspace directions. An active-low
request reverses physical polarity. The pulse starts and ends at physical low;
"persistent" leaves the physical input high. Each row was declared before
execution and run against both driver variants with the same stimulus and
UART program.

| Request | Input | Required records | Capture-only baseline | Observed-edge candidate |
| --- | --- | --- | --- | --- |
| V2 rising | 1,500 µs pulse | rising | rising | rising |
| V2 falling | 1,500 µs pulse | falling | falling | falling |
| V2 falling | persistent high | none | none | none |
| V2 both | no event | none | none | none |
| V2 active-low both | 1,500 µs pulse | falling, rising | rising only | falling, rising |
| V2 active-low both | 1,800 µs pulse | falling, rising | rising only | falling, rising |
| V2 active-low rising | 1,500 µs pulse | rising | rising | rising |
| V2 active-low falling | persistent high | falling | falling | falling |
| V2 active-low rising | persistent high | none | none | none |
| V2 active-low both | no event | none | none | none |
| V1 active-low rising | 1,500 µs pulse | rising | rising | rising |
| V1 active-low falling | 1,500 µs pulse | falling | falling | falling |

Every boot also completed the ordinary live value read and independent GPIO
lock probe, with no pending interrupt or transport error. The live value is
checked against the final public GPIO wire response, including active-low
inversion.

For all 20 V2 boots, the test checks each delivered record's line offset,
request sequence number, per-line sequence number and timestamp. There are
14 delivered records across these boots. With one requested line, the offset
is zero and both sequence numbers start at one and advance together. No-event
cases must have no records. Timestamps must agree with the application event
and cannot go backwards; these are dispatch times, not hardware event times.

## Checking the test itself

The full audit binds the declared inputs, generated guest source, kernel and
module hashes, actual initramfs contents, QEMU arguments, I2C/GPIO observations,
ordered application records and concurrent UART trace. The original result is
reproduced with the actual boot bytes, normally and with Python optimization.
The five new focused tests pass in both modes. The existing 2,063 compiled
handler controls were also rerun; those are mocked C controls, not extra Linux
boots.

Seventy-two altered copies of real V2 records are rejected for wrong line,
sequence, timestamp, missing metadata or duplicate metadata. Three additional
controls change a logical edge direction, reverse the event order, or change
the final live value. The unchanged frozen auditor rejects them through its
requested-edge, event-order and wire-value assertions. These checks redirect
only the copied console text read in memory, leaving original files and hashes
untouched, so rejection cannot be attributed merely to a changed file hash.
All controls also pass under Python optimization.

The first direction-control helper expected rejection at the event-order
assertion. The observer correctly rejected the changed single-edge record
sooner as an unrequested edge. Only that helper expectation was corrected;
the initial copy, helper source and failed check are retained. No driver,
kernel patch or production RTL changed in this follow-up.

## Reproduce or inspect

The [runner and declared plan](../../../experiments/application_gpio_paths/README.md)
reuse the qualified kernel preparation read-only and rebuild the guest
applications. This run used cached dependencies; it is not a fresh dependency
build. Its exact source manifest includes the new, then-uncommitted files in
addition to parent commit `e561c8c0cffc35b8dfee58167e3c4757d46f8915`.

The [result summary](../../../results/application_gpio_paths_20261027.json),
source/observation packet (`results/application_gpio_paths_evidence.tar.gz`, not included)
and [restoration receipt](../../../results/application_gpio_paths_verification.json)
retain the outcomes and identities. Verify the packet from the repository:

```sh
python3 -B -m experiments.application_gpio_paths.evidence verify \
  results/application_gpio_paths_evidence.tar.gz \
  --output build/new-gpio-path-verification.json
```

The packet omits executable boot and simulator bytes. Its bounded adapter skips
only checks of those omitted bytes and requires the remaining audit to equal
the original full result. The full local audit did check the actual boot bytes.
Local output is `build/application-paths-20261027-01/gpio/run-01`.

These are GPA0-only digital tests with the pinned experimental kernel
extension. Multi-line ordering, request reconfiguration, close/reopen lifecycle,
FIFO overflow and debounce still lack this end-to-end coverage. The MCP23017
capture register remains a snapshot, not a lossless event queue. Repeated
unobserved transitions, destructive read-clear races and independent readers
can still lose information. There is no physical timing, SDF, board or silicon
claim. The Buscraft hardware matches the frozen baseline.
