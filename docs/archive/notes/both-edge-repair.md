# Delivering the captured directions through GPIO events

The new `edge_snapshot` candidate delivers **rising then falling** for the
1,500 and 1,800 microsecond pulses through the standard Linux GPIO event
interfaces. All **24 Linux/Buscraft fixtures qualified**, all **12 candidate
requirements passed**, and **4,969 complete UART frames** decoded correctly
and matched their respective isolated references. There were no qualification
failures. The baseline's five both-edge failures remain in the results.

The baseline is the earlier `capture_fix` driver rebuilt against the same
newly patched kernel as the candidate. Its optional metadata callback is
absent, so the GPIO event code retains its original live-read behavior.
Identical input firmware, delays and widths are used within each pair.
Buscraft RTL and the ideal MCP23017 model are unchanged.

| Input and subscription | Baseline records | Candidate records |
| --- | --- | --- |
| V1 rising, 1500 µs | rising | rising |
| V1 rising, 1800 µs | rising | rising |
| V1 rising, no event | none | none |
| V1 rising, persistent high | rising | rising |
| V1 rising, 1300 µs delay / 1800 µs width | rising | rising |
| V1 falling, 1500 µs | falling | falling |
| V1 falling, persistent high | none | none |
| V1 both, 1500 µs | falling only (unmet) | rising, falling |
| V1 both, 1800 µs | falling only (unmet) | rising, falling |
| V2 both, 1500 µs | falling only (unmet) | rising, falling |
| V2 both, 1800 µs | falling only (unmet) | rising, falling |
| V1 active-low both, 1500 µs | rising only (unmet) | falling, rising |

Every case also completes an ordinary live value read of the event line and
the independent GPIO lock probe, with no pending interrupt or transport error.
The active-low case reads logical high after the physical input returns low.
V2 was tested without active-low; V1 supplies the actual active-low boot test.

The 1,800 µs two-record requirement is unchanged. Requiring two records for
the 1,500 µs both-edge case is an explicit new test. The prior experiment's
one-record coalesced requirement, failed 1,800 µs observation and source remain
untouched. The new candidate does not relabel those earlier results.

## What changed

The pinned GPIO event thread normally reads GPIO again to classify a both-edge
interrupt. That read can see low after a captured rising edge and clear the
pending falling edge. The new optional `gpio_chip.get_irq_event_level`
callback instead supplies the physical level of the **currently dispatched
observed edge**. This is a separate metadata operation. The driver's ordinary
`.get` implementation remains byte-identical and continues to read live GPIO.

The driver records successful register observations while holding its bus
mutex. For a pin owning an INTF bit, it follows cached GPIO to captured GPIO
to current GPIO, omitting identical consecutive levels and selecting only the
requested directions. For an unflagged pin, it uses cached to current only.
It prepares at most two entries per pin on the handler's stack. No persistent
queue invents or reconstructs unobserved edges.

Each nested dispatch exposes one immutable snapshot under a separate spinlock,
restricted to its pin and current task. The lock and bus mutex are released
before the nested handler executes. Multiple actions can inspect the same
snapshot. It is invalidated immediately after `handle_nested_irq` returns.
Both cdev V1 and V2 use this callback, apply active-low inversion once, and
drop invalid metadata rather than falling back to a destructive read. Chips
without the callback retain the normal live-read path. Userspace ABI and the
existing cdev event buffer are unchanged.

This requires a kernel extension as well as the driver change. The kernel is
the pinned Linux `50bdc4d44110acb5f45670227b16b9fbbaf08527` with two source
files patched. Both driver variants and the fixture were rebuilt against the
new header. The qualified kernel workspace was copied to a new Docker volume;
the original volume and dependencies remained read-only. There was no network
access, new dependency download, production RTL change or physical test.

## What is still limited

This fixes delivery of the directions represented by the retained samples.
It does not turn INTCAP into an event FIFO. One pulse and several pulses can
produce the same cached/captured/current levels, so the total edge count is
not uniquely recoverable. An unflagged pin's completed pulse is not inferred.

A transition between the GPIO byte snapshot and its destructive terminal
read-clear can still disappear. Independent live reads can also clear pending
events. Failed I2C reads publish no partial metadata or cache update, but may
already have cleared hardware capture. The existing cdev FIFO can overflow.
Per-pin observed order is retained; pin iteration and dispatch timestamps do
not establish hardware event times or global ordering across pins.

Software debounce is unsupported for this pinned MCP nested-IRQ setup and is
outside the test contract. The delayed debounce code is unchanged. There is
no arbitrary pulse-width/rate guarantee, physical timing result, or claim that
this experimental API has been accepted upstream.

## Checks and retained evidence

The exact candidate C fragments pass **2,063 compiled snapshot and lifecycle
controls**, with an independent retained rerun. These exercise all 16 pins,
requested directions, active-low polarity, absent/error callbacks, wrong pin
or task, immutable metadata for multiple actions, invalidation after dispatch,
repeat-service deduplication and every register-read failure. These controls
use task/register/lock mocks; the actual Linux/Buscraft model changes only GPA0.

Source derivations are recomputed before execution and during audit: the two
kernel patches, both complete driver variants, unchanged live `.get`, all
guest variants and the output wrapper. Actual initramfs members, loaded module
hashes, QEMU kernel/initrd paths, public I2C and GPIO traces, ordered event IDs,
live read values and concurrent/isolated UART traces are checked.

The independent audit matches the original audit normally and under Python
optimization. Additional tamper tests reject stale preparation tools, source
and header substitutions, wrong guest subscriptions, altered QEMU paths,
wrong event order/live values, and substituted cpio members. A packet control
also rejects a corrupted plan under `PYTHONOPTIMIZE=1` and `-O`.

Three preparation problems remain recorded: the initial empty-output guard
rejected the launcher's volume receipt; a later post-build check wrongly
compared verification timestamps; and the first run's control harness exposed
a GCC signedness warning missed by local Clang. These were corrected before
the final execution freeze. All failed attempts and build logs remain; the
new kernel's existing RWX LOAD-segment linker warnings are retained as well.

The [summary](../../../results/both_edge_repair_20261027.json),
portable source/observation packet (`results/both_edge_repair_evidence.tar.gz`, not included),
and [restoration receipt](../../../results/both_edge_repair_verification.json) retain
the exact outcomes and identities. Full local output is
`build/application-followup-20261027-01/both-edge/run-02`. The packet omits
executable boot bytes. Its explicitly bounded adapter skips only those binary
and cpio/rootfs byte checks, retains all other audit checks, and requires its
result to equal the original full audit. The full local audit did check the
boot bytes.

```sh
python3 -B -m experiments.both_edge_repair.evidence verify \
  results/both_edge_repair_evidence.tar.gz --output build/new-both-edge-verification.json
```

The [reproduction instructions](../../../experiments/both_edge_repair/README.md)
describe the separate kernel preparation and 24-boot runner. Exact executed
files are frozen independently of the parent commit and later documentation.

The later [attribution organization](../../../experiments/APPLICATION-NOTICE.txt)
keeps the board fixtures' root notice unchanged. For a full re-audit of the
local execution, import its auditor from the retained source snapshot, which
includes the exact execution-time notice. This preserves the auditor's strict
source checks. From the repository root, using the retained local output:

```sh
python3 -B - <<'PY'
import sys
from pathlib import Path
run = Path('build/application-followup-20261027-01/both-edge/run-02').resolve()
sys.path.insert(0, str(run / 'sources'))
from experiments.both_edge_repair.audit import audit
result = audit(run)
if result['status'] != 'qualified' or result['candidate_requirements'] != 'met':
    raise SystemExit(result)
print(result['qualified_cases'], result['candidate_requirements'])
PY
```
