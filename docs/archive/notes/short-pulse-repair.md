# Repairing the captured rising notification

The separate `capture_fix` candidate repairs the known 1,500 microsecond
rising-only requirement in the pinned Linux fixture. The original
`complete_fix` driver remains unchanged. Both receive the same 10 microsecond
delay, 1,500 microsecond pulse, firmware, guest binary, kernel, peripheral
model and Buscraft RTL. The original requires one notification and observes
zero; the candidate observes one rising notification.

All **18 Linux/Buscraft fixtures qualified**, with zero qualification failures.
The candidate satisfies **8 of 9** predeclared application requirements; the
full plan remains **unmet** because both-edge 1,800 microseconds produces only
one falling record in both drivers. Both the runner and supplementary sequence
checker return **2**, preserving that negative result.

| Input / subscription | Required records | Original | Candidate |
| --- | --- | --- | --- |
| 10 µs delay, 1500 µs pulse / rising | rising | none (unmet) | rising |
| 10 µs delay, 1800 µs pulse / rising | rising | rising | rising |
| No event / rising | none | none | none |
| Persistent high / rising | rising | rising | rising |
| 1300 µs delay, 1800 µs pulse / rising | rising | rising | rising |
| 1500 µs pulse / falling | falling | falling | falling |
| Persistent high / falling | none | none | none |
| 1500 µs pulse / both | falling, coalesced | falling | falling |
| 1800 µs pulse / both | rising then falling | falling (unmet) | falling (unmet) |

All nine pairs have byte-identical recorded public-pin rows and I2C transfer
ledgers. The candidate changes the missed rising notification without changing
the input or its timing. All ordinary GPIO reads complete and pending IRQs
clear. Each concurrent UART output/enables/edge-time trace matches its isolated
reference exactly; all **3,556 complete frames** decode correctly. Partial
last frames are excluded.

This is a software driver change, not a longer-pulse workaround. The
[source-bound patch](../../../experiments/short_pulse_repair/patch.py) accepts only
SHA-256 `a97d31530c474c17ee28d983740322c5c357e5a58be8bd2ed3bf30574004b884`,
the historical `pinctrl-mcp23s08.c` at Linux commit
`884af72c90016cfccd5717439c86b48702cbf184`. The run retains the full corresponding
source, generated unified patch, compiler commands and new module bytes.

The old predicate notices that interrupt capture changed, but selects rising
or falling using the later GPIO value. When capture is high and GPIO has
returned low, a rising-only subscriber gets no event. The candidate retains
the existing current-level rule and adds the captured direction only when
that pin owns an INTF bit, uses input-change mode, and requests a single edge.
One combined predicate dispatches at most once per pin in a service. The
zero-INTF return, cache update, unlock paths, falling return edge and existing
both-edge/level rules remain intact.

The capture is not an event FIFO. A completed pulse on another, unflagged pin
is intentionally not attributed, even if that pin appears in a bank snapshot.
Repeated transitions between reads cannot be counted. Interrupts arising
across the separate bank transfers, or cleared by an independent GPIO read,
remain limitations. No all-pulse or all-traffic guarantee follows.

## What the additional controls mean

The exact original and patched handlers were extracted from their full
hash-bound sources and compiled into a register-snapshot harness. The
candidate passes 1,038 controls: all 1,024 combinations of three Boolean
snapshots, pin ownership and edge subscriptions across 16 pins, plus read
errors, repeated service, level mode, and same-bank/cross-bank controls.
The original has 36 mismatches against this expanded contract. These are
compiled-handler controls, not extra Linux boots or a multi-pin peripheral
hardware simulation. The Linux/Buscraft fixture changes only GPA0.

For a valid capture, the independent oracle considers transitions through
cached GPIO, captured GPIO, and current GPIO. For an unflagged pin it uses
cached-to-current GPIO only. This preserves the falling return edge of a
low-high-low pulse while recovering its rising direction for rising-only
subscribers. At most one nested notification is required per service.

Linux's GPIO character-device interface treats both-edge subscriptions
differently: its event thread reads GPIO again to choose the label. The
[pinned implementation](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/gpio/gpiolib-cdev.c#L1547-L1589)
therefore cannot identify a past rising edge from the driver's nested-IRQ
call alone. The candidate deliberately preserves that behavior. This is a
limitation of the proposed narrow repair, not a claim that two records are
recoverable from one capture.

The retained both-edge 1,800 µs trace shows why the declaration fails: the
driver samples GPIO high about **1,594.975 µs** after the rise, the pulse falls
at **1,800 µs**, and the subsequent GPIO read samples low at **2,130.025 µs**.
The cdev thread emits one falling label and the read clears pending state.
These reads, values and timings agree with the independent wire reconstruction
in both variants. For the repaired 1,500 µs rising case, capture is high at
**1,059.925 µs** and GPIO is low at **1,594.975 µs**; the candidate uses that
flagged capture to deliver the one required rising notification.

## Reproduction and evidence

The [experiment instructions](../../../experiments/short_pulse_repair/README.md)
describe the new runner. It uses the existing qualified local runtime and
kernel build volume read-only, with container networking disabled, and builds
only the candidate driver, fixture and guest variants in a new directory.
No qualified old output is overwritten. The independent wire checker retains
the previous public-loader, I2C, device-state, RPC, notification and concurrent
UART checks, with an explicit falling/both-edge subscription extension.

The raw run is under
`build/application-repairs-20261028-01/short-pulse`. The source and binary freeze
records parent `d61e8ff212e261822bc056003e0a71059a3290f3`; exact executed files
are identified by the manifest, including uncommitted additions. The kernel
and original driver modules are reused qualified dependencies. This is not a
new kernel, runtime image, or network dependency build.

A separate sequence checker was added after execution started, following
independent review. The frozen plan already declared the both-edge labels
in prose; the first auditor checked count and allowed labels but not their
order. The supplementary check compares full sequences, requires exactly
18 unique qualified cases, binds raw console bytes to the original audit's
digests, and returns a failure for mismatches. It does not modify the frozen
auditor, plan, observations or expectations.

Nine unit tests pass. Sequence acceptance includes nine positive sequences,
seven deliberately wrong sequences, six complete-report corruption controls,
and subprocess checks of success, unmet-requirement and qualification-failure
exit codes. A preliminary local harness build failed because the unchanged
historical handler has an unused IRQ argument under `-Werror`; its log remains
in the sibling `short-pulse-controls-local` directory. The compiled controls
then used `-Wno-unused-parameter`, without changing either handler.

Packet verification also passes under optimized Python. A corrupted plan with
an internally updated packet index is rejected under `PYTHONOPTIMIZE=1` and
`-O`, proving the frozen-plan acceptance check remains active. The first
development packet and its successful unoptimized check are retained; review
replaced disableable `assert` checks with explicit requirements before the
final packet was built. No simulation or recorded outcome changed.

After execution, the embedded Linux patch's SPDX header was corrected to
GPL-2.0-only; the generated driver bytes are identical. The reproduction script
also gained a conservative non-Unix `DOCKER_HOST` rejection before any Docker
call. An explicit remote-override control exits 2 without creating output.
The shared NOTICE was updated afterward. The original snapshots remain and
`post-run-source-association.json` records these exact diffs and hashes.

The result summary (`results/short_pulse_repair_20261028.json`, not included),
source/observation archive (`results/short_pulse_repair_evidence.tar.gz`, not included), and
[restoration check](../../../results/short_pulse_repair_verification.json) retain all
18 outcomes, including unmet requirements. The archive omits executable boot
bytes; its verification rechecks sources and observations, not the omitted
kernel, modules, guests or initramfs. The local full re-audit did recheck those
bytes and exactly matched the original audit.

```sh
python3 -B -m experiments.short_pulse_repair.evidence verify \
  results/short_pulse_repair_evidence.tar.gz --output build/new-pulse-verification.json
```

To re-audit the full local output after the documented attribution/reproducer
changes, run from the unchanged source snapshot:

```sh
cd build/application-repairs-20261028-01/short-pulse/sources
python3 -B - <<'PY'
from pathlib import Path
import json
from experiments.short_pulse_repair.audit import audit
output = Path.cwd().parent
report = audit(output)
if report != json.loads((output / 'audit.json').read_text()):
    raise SystemExit('Re-audit differs from the retained result')
print(report['status'], report['candidate_requirements'])
PY
```

These are functional RTL results with an ideal digital MCP23017 peripheral.
Bus operations and explicit 5 microsecond queries advance simulated time;
Linux CPU execution and IPC waiting do not. No physical pulse-width limit,
board result, silicon measurement, SDF timing result, or current-upstream
Linux defect is established.
