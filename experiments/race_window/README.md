# Interrupt-race window experiment

**Current selected hardware: Buscraft, with explicit pin routing and output permissions.**
See the [current migration guide](../../docs/pin-routing-migration.md) and the current-profile instructions below
before wiring or loading. Earlier `legacy-v1` and fixed-bank `flex-v2` examples
are retained compatibility workflows; their pin assumptions do not declare a
Buscraft route. Always select the actual hardware profile explicitly.


This bounded experiment maps one persistent GPA0 rise across selected register
read boundaries in three complete, unchanged Linux MCP23017 driver revisions.
The pre-execution [plan](plan.json) declares 30 fresh boots: three revisions times
eight delayed inputs, a before-service input, and a no-input control. The delay
grid is 10, 90, 120, 450, 575, 665, 1100 and 1300 microseconds. The plan and
[prediction notes](prediction-notes.md) must remain unchanged after execution.

The question is whether the input is reported, consumed without a notification,
or followed by a blocked ordinary GPIO read. It is not a new discovery of the
upstream bugs, a physical timing measurement, or a preference study.

## Stimulus and clock model

`program.py` compiles a separate 54–60-word one-shot program for the unchanged
64-word ASIC. It recognizes the common address/pointer/read-address prefix of
the first INTF read, then executes fixed public-ISA WAIT instructions, raises P2,
and parks. One WAIT instruction consumes its operand plus one core clocks;
multiple WAITs implement longer delays. This is a new bounded timing recipe,
not the earlier signal-counting, repaired transaction-lifetime trigger. Its
delay depends on the declared 20 MHz core clock. Recognition latency is measured
from the actual read-address ACK fall to the actual P2 transition, with the
plan's explicit allowance. No later read is required to generate the input.

The digital MCP model receives the actual RTL P2 output as GPA0. It never sees a
driver revision or expected answer. SDA/SCL, P2, IRQ and public loader signals
are retained. The independent auditor reconstructs the loaded instructions,
bus bytes, register snapshot and clear boundaries, event placement, kernel
transport, userspace notifications and post-read lock progress.

Guest computation and socket waiting advance **no simulated chip time**. Bus
transfers and explicit query idles do. This is functional QEMU/RTL coupling,
not calibrated physical Linux scheduling. The peer's whole-byte snapshot at
the preceding ACK fall is an explicit model assumption, not a guaranteed
physical MCP23017 sampling aperture.

`kernel_fixture.c` is a copy of the earlier fixture with a read-only monotonic
parent-unmask counter. The guest snapshots it before ARM, then waits for the
first parent handler to complete before issuing clock queries. Exactly 300
queries, each advancing 100 core clocks (5 microseconds), provide a 1.5 ms
minimum idle horizon even when the repaired driver omits later reads. No query
idles are added within the old driver's first handler. Later IRQ services may
interleave with queries through the kernel's existing serialized RPC transport.
The counter does not change IRQ dispatch, model a driver, or select an outcome.

The fixture retains complete observations in memory and checkpoints every 25
clock queries; arming, transfers, normal completion and failures always write
a snapshot. A forcefully interrupted run may lack its last 24 query records and
is incomplete. Qualification still requires all 300 recorded queries. The first
local attempt is retained separately: it hit a guest observation timeout while
rewriting the whole trace after every query. The second attempt changes this
checkpoint cadence and uses two workers; predictions, stimulus programs, kernel
and driver/guest binaries are unchanged. A wall-time speedup is not an outcome
of the race experiment.

The new guest is linked with `linux_physical_profile/outputs.c` using
`--wrap=ioctl`. That existing wrapper requests GPIO7/GPIO15 as output-low via
real kernel GPIO ioctls and retains their descriptor. This produces the plan's
current MCP23017 pin profile; compiling `guest.c` alone would not qualify.

## Reproduce using existing dependencies

The development execution uses the already verified release's local runtime,
kernel build volume, kernel Image and driver modules. Only the new fixture and
guest are rebuilt. This is **cached dependency reuse**, not a new clean-runtime
qualification. It does not replace the earlier release's fresh-build evidence.

Supply a local Linux ARM64 Docker image ID containing the release toolchain, a
compatible existing kernel build volume, and the complete retained
`linux-build/linux-integration-01` artifact directory. It must contain the
kernel archive/download record, upstream sources, kernel artifacts and all
three variants' driver modules, not just a copy of the executable files:

```sh
bash experiments/race_window/reproduce.sh \
  --runtime-image sha256:YOUR_VERIFIED_LINUX_RUNTIME_ID \
  --kernel-volume YOUR_EXISTING_KERNEL_BUILD_VOLUME \
  --artifacts /absolute/path/to/linux-integration-01 \
  --dependency-binding /absolute/path/to/consolidated-release/completion.json \
  --output build/race-window-reproduction-01 \
  --jobs 2
```

`--dependency-binding` is required. It identifies the accepted consolidated
run's `completion.json`, with its neighboring `linux-build/linux-release-01`
reports. The checker follows the recorded report hashes to source-to-binary
provenance, verifies the pinned kernel archive and all nine upstream driver
source identities, then compares the supplied kernel and per-variant modules
to those accepted binary identities. The selected runtime and read-only kernel
build volume must match that build too. An arbitrary artifact directory cannot
qualify merely by freezing its own hashes. This checks local build provenance;
it is not external attestation or another independent compilation.

The output directory must be new. The script requires a local Unix-socket Docker
context and uses no network for compilation or execution. Dependencies and the
kernel volume are mounted read-only. It copies the small fixture sources into
the output directory, builds them, freezes the plan/source/binary identities,
runs all 30 boots, independently audits the result, and executes the evidence
controls. Its freeze records a UTC timestamp and prediction-notes hash as well
as source and binary identities. All commands and logs
are retained, including failures. An execution invocation authorizes that new
run; the script does not rewrite the original frozen predictions.

The essential build commands, inside the pinned runtime, are:

```sh
make -C /kernel-work/build ARCH=arm64 M=/path/to/copied/fixture-source/race_window modules
gcc -static -O2 -Wall -Wextra -Werror \
  experiments/race_window/guest.c experiments/linux_physical_profile/outputs.c \
  -Wl,--wrap=ioctl -o /path/to/new/guest
```

The fixture's relative include also needs the unchanged
`linux_integration/guest_protocol.h` in the adjacent source directory. The
reproducer creates this directory layout. No production RTL or upstream driver
source is changed.

## Obtain fresh dependencies instead

Run the established [consolidated release procedure](../../demo/submission/README.md)
from a separate clean, full-history checkout at its supported historical commit
`c23ef8aecb6926b8cb5cf50fa44df7f374e9a855`. Do not run this legacy wrapper on
the current Buscraft checkout. The [two-checkout instructions](../../docs/short-pulse-clean-dependencies.md)
show dependency construction followed by the current reusable short-pulse test:

```sh
./demo/submission/run.sh --fresh-runtime --output "$PWD/build/consolidated-fresh-01"
```

That procedure rebuilds both runtime images without Docker layer cache, downloads
the pinned sources, and builds the kernel and drivers in a new empty volume.
Its completed output records the Linux runtime ID in `runtime-binding.json`,
the retained kernel volume in `lifecycle.json`, and the artifacts at
`linux-build/linux-integration-01`. Pass those values, that artifact path and the completed output's `completion.json`
to the race-window reproducer above. The same binding schema accepts the new
compiled identities; it does not require them to equal the earlier cached binaries. The base-image blobs may already be cached;
the release documentation states the exact fresh-build boundary. This route is
available for reproduction; whether it was actually executed for a particular
sweep must come from that run's receipts, not this recipe.

## Read the result without hiding discrepancies

The frozen receipt precedes every DUT run and binds the plan, source file hashes,
binary identities and immutable runtime image. The runner snapshots the source
and saves each boot's QEMU console, simulator log, pin observations, RPC ledger,
initramfs identity and execution receipt. The auditor separates:

- **Qualification failures:** missing stimulus, wrong placement, changed
  program, incomplete execution, or inconsistent evidence. These cannot be
  counted as successful driver behavior.
- **Qualified prediction discrepancies:** correctly placed, fully observed
  cases whose driver behavior differs from the source-grounded prediction.
  These remain in `prediction_discrepancies`, even if infrastructure qualifies.

An audit exit code of zero means evidence qualified; inspect
`prediction_comparison` and `prediction_discrepancies` separately. Keep failed
attempts and unfavorable outcomes. Changed predictions require a separately
numbered plan and run. The 10-second blocked-read observation is bounded evidence
of mutex nonprogress, not proof of an eternal deadlock. No result here proves
manufactured silicon, analog behavior, universal schedules, developer preference
or superiority over capable alternatives.

`test_audit.py` provides nine altered-evidence controls covering event placement,
IRQ clear, loaded instructions, notification count, query duration, completion
marker, matrix completeness, frozen predictions and source identity. A separate
positive control verifies that a qualified disagreement is retained. These are
available checks, not a claim that they passed for a particular run; the actual
`controls.json` supplies that result. The reproducer runs them automatically
after the independent audit. They can also be invoked on an existing matrix:

```sh
python3 -m experiments.race_window.test_audit build/EXISTING_MATRIX \
  --output build/NEW_CONTROLS_REPORT.json
```

The historical attempt02 used `audit_console.py` to split the exact
`random: fast init done` suffix after complete RPC JSON. Its original failures
and raw logs remain unchanged. The October 27 engine-1 rerun exposed another
console collision: `sched: RT throttling activated`, printed by
`kernel/sched/rt.c:974` in the pinned Linux revision. All 30 boots completed,
but the original adapter correctly rejected this unfamiliar suffix.

Fresh reproductions use the additive `audit_console_v2.py`. It must be included
in the pre-execution source freeze and leaves the historical adapter unchanged.
It splits only those two complete, exact messages after valid RPC JSON and
records the original line hash, unchanged JSON hash and actual suffix. Unknown,
truncated, altered, concatenated or extra trailing text still fails, as does an
altered RPC record. The unchanged original auditor runs first and its result is
retained. Wire observations, complete clock-query counts, application outcomes
and all existing qualification rules are then checked. The scheduling message
is retained as a guest-kernel diagnostic; it does not change modeled time or
excuse a missing query or incorrect result. The old failed engine-1 run is not
requalified by this change; qualification requires a fresh source-frozen run.

Five separate dependency controls reject a different runtime, mislabeled
driver source/module, an unbound release report and a mismatched saved run.
The dependency association for attempt02 was checked after execution against
the earlier accepted release; it is not a retroactive prediction/source freeze.


For the original sweep, dependency association was checked after execution
using `tools/check_race_window_dependencies.py --matrix build/race-window-run-02`
and the accepted dependency release. That separate report binds the original
`input-binaries.json` and freeze hashes; it does not rewrite them or claim the
new checker was part of the original pre-execution freeze. Future invocations
of `reproduce.sh` perform and freeze this check before DUT execution.

## Two-engine candidate profile

Append `--hardware-profile flex-v2 --engine 0` to the reproduction command to
run the frozen 30-boot prediction grid on the two-engine candidate. Engine 1
is also selectable. The default remains `legacy-v1` engine 0. The reproducer
freezes the chosen profile, engine, candidate RTL and profile table before any
DUT execution; the audit rejects mismatched profile/engine receipts.

The candidate uses UI for the shared nibble-framed loader and its chosen UIO
bank for SDA/SCL/GPA0/IRQ. The other engine remains idle. The independent public
wire observer reconstructs the new loader framing and validates the actual
GPA0 event against the original register-read boundaries. Predictions, device
model, kernel, driver variants and compiled stimulus instructions are unchanged.
Only the interface and RTL selection change. The sweep measures autonomous
instruction timing, so longer pre-arm loading does not redefine event placement.
Earlier host-assisted deadline evidence must not be transferred to this profile.

Use a new output directory for every hardware profile. The original reports
remain historical evidence for their own source and interface; they are not
silently relabeled as candidate results. The recorded hashes identify the source
files for each candidate run, while `source_release_commit` in the unchanged
prediction plan continues to identify the original prediction baseline.

## Configurable routing (Buscraft)

Use commit `9fe0aa80db5a562dad1f4f83c2c468822c949865` or a descendant for
this command. The original October 18 draft at `9ee80c9` predates repairs to
profile acceptance and the pre-execution routing declaration. See the
[revalidation record](../../docs/archive/notes/revalidation-2026-10.md) for the two fresh
30-case reruns and the preserved failures.

Run with `--hardware-profile flex-v3 --engine 0` (or1), using a new freeze and
output directory. The shared Linux fixture uses UIO2/0/5/3 on engine0, or UIO6/4/1/7 on engine1,
mask4, and verifies route commit/readback before arming. It first releases
the stopped peer's P1 reservation (default map, mask13), with full readback.
Both simulation and independent observation reject any physical output outside
the declared writable routes, including unused pins in the former fixed bank. The pre-execution freeze
must include `hardware_profile`, `engine`, `pin_mapping`, `writable_mask`, the
current source file hashes, exact binary identities and immutable runtime image.
The production `src/flex*.v` is compiled for every new case. The existing
30-case timing plan and independent public-pin observer remain in force;
prior fixed-bank receipts cannot stand in for a new routing execution.
