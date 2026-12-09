# Recovery application at 20 and 40 MHz

This repeats the complete Linux recovery application on the experimental
candidate at both clocks. The target's operation deadline stays at 16 ms,
I2C half-periods stay at 5 us, and the independent UART stays at 156,250 baud.
The default 20 MHz firmware words remain unchanged. At 40 MHz, LIMIT changes
from 1250 to 2500 and the UART bit count from 128 to 256. Explicit WAIT durations
also retain their time values.

At each clock, five real Linux boots exercise a healthy transaction, approval
loss at each of three ACK boundaries, and a deliberately stale retry payload.
The application uses the same open I2C descriptor for its changed-payload retry.
Each boot has a separate isolated UART reference. The existing independent
application observer still requires the same bytes, ACK ownership, bus release,
stale-approval rejection, selected-engine rearm, kernel transport controls and
application results. A successful stale-payload ioctl must still fail freshness.

The runner derives isolated copies of the retained fixture. It records every
source change, binds the candidate RTL by hash, and leaves the original
fixture, plans, archived observations and production RTL untouched. The
derived verifier changes only its expected plan and core identities. A new
check observes every actual project-clock edge in the fixture and requires
the aggregate cadence and endpoints to cover the complete captured interval.

Run from the repository root with an existing qualified dependency build:

```sh
python3 -B -m experiments.clock40_recovery.run \
  --dependency-build /path/to/qualified-linux-dependency-build \
  --output build/recovery-clock-fresh
```

The dependency directory must contain its original `completion.json`, kernel
artifacts and local Docker volume identity. The existing dependency checker
runs before and after each clock's execution. The small fixture module and
guest executables are rebuilt. The kernel and immutable local runtime are
cached, and containers have no network access. Existing output directories
are refused so failures remain available.

Run migration guards with:

```sh
python3 -B -m unittest experiments.clock40_recovery.test_migration
```

These are real Linux I2C core, i2c-dev and application executions coupled to
functional RTL. Chip time is virtual and stops during guest or IPC waits.
They do not measure physical host latency, SDF timing, electrical behavior or
silicon. The generic ACK target is not a register-accurate sensor model.

The [combined results](../../docs/archive/notes/byte-operations-and-40mhz-applications.md)
include ten completed Linux boots and the final read-only re-audit. Review
tightened the outer observer's case inventory and receipt bindings after
execution; original source snapshots, raw runs and the false-pass probe were
preserved. Each positive case still passes, and both deliberately stale retry
payloads are still rejected by the public-wire application observer.
