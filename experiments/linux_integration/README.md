# Run the full Linux/RTL example

**Current selected hardware: Buscraft, with explicit pin routing and output permissions.**
See the [current migration guide](../../docs/pin-routing-migration.md) and the current-profile instructions below
before wiring or loading. Earlier `legacy-v1` and fixed-bank `flex-v2` examples
are retained compatibility workflows; their pin assumptions do not declare a
Buscraft route. Always select the actual hardware profile explicitly.


The [review](../../docs/archive/notes/full-linux-integration-review.md) explains the result and
limits. This is an isolated development experiment. Earlier releases remain
unchanged. No hardware, SSH, remote execution or GPU is used.

## Retained run

`build/linux-integration-01/matrix-01` contains nine fresh guest boots, each
coupled to the actual production RTL. `audit.json` checks observed outcomes;
`audit-controls.json` records six rejected altered-evidence controls. The four
`preflight-*` directories retain earlier failed setup attempts.

The runtime image and packages are recorded under `build/linux-integration-01`.
The base reviewer runtime was reused; QEMU and kernel-build packages were
installed in a separate image from the existing signed Debian snapshot. This
was not a new cold build of all earlier reviewer dependencies.

## Reproduction in a fresh checkout

Use local Docker on Linux ARM64 (the tested architecture), Python 3, network
access for the initial pinned public-source downloads and sufficient disk space
for Linux source/build files. Use a new checkout and Docker volume: the scripts
refuse to replace an earlier run. Keep the full GPL source archive and licenses
with kernel/module binaries if redistributing the resulting packet.

Build the pinned reviewer runtime if its local tag is absent, then the separate
Linux experiment image:

```sh
docker build --platform linux/arm64 -t protocol-emulator-reviewer:2a3556117704-arm64 -f demo/reviewer/Dockerfile demo/reviewer
docker build --platform linux/arm64 -t protocol-linux-integration:20261004 -f experiments/linux_integration/Dockerfile experiments/linux_integration
python3 -B experiments/linux_integration/prepare_sources.py
docker volume create protocol-linux-reproduction
```

The following commands run from that fresh checkout. `$PWD` must be its absolute
path. The mounted source is writable while compiling the separate fixture and
writing evidence; the production RTL is not edited.

```sh
docker run --rm --network none --cpus 6 --memory 6g -v "$PWD:/work" -v protocol-linux-reproduction:/kernel-work protocol-linux-integration:20261004 python experiments/linux_integration/build_kernel.py
docker run --rm --network none -v "$PWD:/work" -v protocol-linux-reproduction:/kernel-work protocol-linux-integration:20261004 python experiments/linux_integration/prepare_guest.py --output build/linux-integration-01/driver-modules
docker run --rm --network none -v "$PWD:/work" -v protocol-linux-reproduction:/kernel-work protocol-linux-integration:20261004 make -C /kernel-work/build ARCH=arm64 M=/work/experiments/linux_integration modules
docker run --rm --network none -v "$PWD:/work" protocol-linux-integration:20261004 gcc -static -O2 -Wall -Wextra -Werror experiments/linux_integration/guest.c -o experiments/linux_integration/guest
docker run --rm --network none --cpus 6 --memory 3g -v "$PWD:/work" protocol-linux-integration:20261004 python experiments/linux_integration/run.py --output build/linux-integration-01/matrix-new --jobs 2 --fixture experiments/linux_integration/kernel_fixture.ko --guest experiments/linux_integration/guest
python3 -B experiments/linux_integration/audit.py build/linux-integration-01/matrix-new --output build/linux-integration-01/matrix-new/audit.json
python3 -B experiments/linux_integration/test_audit.py build/linux-integration-01/matrix-new --output build/linux-integration-01/matrix-new/audit-controls.json
```

`run.py` also accepts one `--variant old|race_fix|complete_fix` and one
`--condition none|before|late` for engineering diagnostics. Only all nine cases
satisfy the complete audit. The runner retains logs when any case fails.

These commands consolidate the steps exercised during development. The final
documentation sequence has not been rerun from an entirely new dependency
installation. Fresh dependency reproducibility remains separate from the
completed nine-case execution.

## Fixture boundaries

`kernel_fixture.c` supplies a virtual I2C adapter and modeled level IRQ source.
`guest.c` uses actual GPIO character-device ioctls and brokers I2C requests
over virtio serial. `bench.py` turns those requests into bus pins and loads the
ASIC through public commands. `peer.py` models only the documented register
subset exercised here. The Linux driver is downloaded unchanged.

The kernel and chip have separate time domains. Socket/guest waiting advances
no RTL time. Bus and IRQ boundary timing is therefore explicitly virtual;
neither wall-clock durations nor QEMU instruction execution establish physical
I2C timing, a hardware watchdog limit or board behavior.

The final GPIO-value request is a separate mutex-progress probe. Handler
notification/IRQ observations are captured before it. The guest powers off
after the result is acknowledged, before descriptor cleanup could issue more
I2C operations. Normal driver removal and shutdown are not tested.

## Two-engine candidate

The accepted interface remains the default, `--hardware-profile legacy-v1`.
Select `--hardware-profile flex-v2 --engine 0` (or `--engine 1`) to compile the
qualified candidate RTL and load through its UI-only, three-frame transport.
An invalid profile or engine is rejected before a run directory or simulator
is created. `--artifacts /absolute/path/to/linux-integration-01` selects an
existing complete dependency build; omitting it retains the original location.

The candidate maps SDA, SCL, GPA0 and IRQ to UIO0–3 for engine 0, or UIO4–7 for
engine 1. All UIO pins belong to protocol engines: the fixture never applies
legacy loader signals to them. It serializes the shared request toggle, holds
fields before and through ACK, clears the selected engine before loading, and
keeps the chip clock running. The other engine stays reset/idle in this example.
Profile and engine are recorded in every execution and observation receipt.

The observer independently decodes nibble framing and selected-engine identity,
reconstructs the loaded words, checks public pin aliases and output enables,
and retains the same Linux notification, interrupt and mutex-progress checks.
The candidate still executes the unchanged 64-word late-event image. This tests
application compatibility; it does not measure the new transport's host-assisted
latency or demonstrate concurrent Linux applications on both engines.

Run the same audit and altered-evidence controls on the new matrix. Keep the
legacy matrix alongside it. No physical board, analog timing or calibrated
Linux/chip wall-clock relationship is implied by either profile.

## Configurable routing (Buscraft)

The same runner accepts `--hardware-profile flex-v3 --engine 0` (or1). This
fixture deliberately uses nondefault routes P0/P1/P2/P3 = UIO2/0/5/3 on engine0, or UIO6/4/1/7 on
engine1, with mask4. It stages/commits only the stopped selected engine,
reads back all entries, and first explicitly releases the stopped peer's
P1 reservation using its default mapping with mask13. The event output crosses
the former bank boundary; all other peer reservations remain intact. Production
`src/flex*.v` identities, the map and mask are bound in fresh receipts. The
independent observer reconstructs both routing commands and readback before
checking the physically mapped bus and event; the original nine guest cases,
GPIO ABI and actual 64-word image remain unchanged. Run the full audit and
altered-evidence controls on each fresh matrix. Cached dependency reuse is
permitted and separately identified; it never substitutes an older RTL outcome.
