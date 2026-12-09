# Stalled control host: real Linux error and retry

This focused extension connects the unchanged Buscraft controlled-ACK target to
an actual Linux `I2C_RDWR` application. The same guest binary makes a two-byte
write to address `0x20`, asks the independent fixture to reconnect its control
path, then retries. A separate approval-client process exits after two approvals
in the fault case. Its closed socket causes the third approval to be withheld;
the I2C transport, chip clock and UART continue.

Read `plan.json` for the predictions and limits declared before the measured
run. The healthy control provides all three approvals. Both cases include a
stale RESUME, explicit selected-engine rearm and a second real kernel transfer.
Each has an identical-duration isolated UART reference. Public observations,
QEMU serial output, kernel responses and application errno are retained.

This is a generic Linux I2C application using the actual kernel I2C core,
`i2c-dev`, and our virtual adapter. It does not probe the MCP23017 driver,
emulate storage or demonstrate MCP interrupt recovery. The existing adapter
supports only address `0x20`; the wire bytes are `40 00 5a`. The unchanged
50-word ACK firmware receives but does not independently validate those bytes.
The UART program is unchanged at 11 words.

## Fixture repair found during integration

The first engineering attempt used the previous kernel module. Its signed
negative response was compared with an unsigned message count, so `-EIO` was
mistakenly rejected as an oversized positive result. The successful control
completed, but the fault case reported `kernel response ABI: Protocol error`.
That failure remains recorded. It is a bug in our virtual adapter, not Linux
or the chip. `kernel_fixture.c` is a new copy with exactly one comparison
repair. The old source and module remain untouched. `build_fixture.py` rejects
any additional source difference and records the actual build and kernel hashes.
Each new guest boot also checks that an oversized positive status is still
rejected with `EPROTO`, before sending the actual wire-derived response.

## Reproduce

Use Python 3.10+, Bash, Git and local Docker with Linux ARM64 containers. Start
from a clean, committed, full-history checkout. Follow the
[clean reproduction guide](../../docs/archive/notes/stalled-host-clean-reproduction.md) to
build and qualify the separate historical dependencies. That setup is a
separate, longer operation; the command below reuses its successful release.
No hardware, GPU, SSH or paid service is involved.

From the current repository root, provide only the completed dependency release
and a new output directory:

```sh
bash experiments/stalled_host_linux/reproduce.sh \
  --dependency-release /absolute/path/to/dependency-source/build/consolidated-fresh-01 \
  --output build/stalled-linux-review-01
```

If the documented dependency download was blocked, a separately completed
Linux-only recovery from `tools/recover_linux_dependencies.py` is also accepted
with explicit opt-in:

```sh
bash experiments/stalled_host_linux/reproduce.sh \
  --dependency-release /absolute/path/to/linux-dependency-recovery-01 \
  --allow-verified-source-cache \
  --output build/stalled-linux-review-recovery-01
```

That recovery verifies pinned cached source bytes and rebuilds the kernel,
modules and guests through all 25 qualification phases. It reuses its recorded
runtime and retains the earlier failed download. It does not repeat the reviewer
run or claim fresh source downloads. The default command still requires the
original pinned clean dependency release. Both modes check dependency identities
before and after execution and freeze the checker with its imported validators.

The command discovers the immutable runtime image, retained kernel volume and
artifact directory from the accepted dependency receipts. It verifies their
source-to-binary provenance, checks the actual kernel build volume, and requires
a local Unix-socket Docker endpoint. It freezes committed execution source,
builds the one-line adapter repair against that exact read-only kernel build,
then runs the existing preparer and runner. The runner compiles a new statically
linked guest and executes two Linux boots and two isolated UART references with
container networking disabled. The unchanged plan, RTL and firmware remain the
experiment's contract.

Successful completion exits 0 and writes `report.md` and `receipt.json` under
the new output. `audit.json` contains both independent observations and all 22
corrupted-evidence controls. `run/` retains the frozen inputs, raw serial/wire
observations, boot products and execution receipts; `fixture/` retains the new
module build. Dependency identities and every tracked source byte are checked
again after execution. The outer receipt distinguishes this fresh experiment
execution from the separately completed dependency build.

Any failure exits nonzero and preserves its output, logs and failure receipt.
An invalid or existing output path is rejected without altering that directory.
Keep failures and use a new output name for another attempt. The original
retained measurement used cached dependencies; these instructions alone do not
establish a new clean-dependency result.

For focused command preflight controls without Docker or simulation:

```sh
python3 -B -m unittest experiments.stalled_host_linux.test_reproduce
```

The original measured local run retains binaries and initramfs. The distributed
evidence packet retains source, compilation records and observations; omitted
executables and generated products are explicitly inventoried by identity.
Restoring that packet can repeat its evidence audit, not reboot Linux or verify
an omitted binary. Reproduction rebuilds those components from their sources.
Linux source revision `50bdc4d44110acb5f45670227b16b9fbbaf08527` and the runtime's
pinned BusyBox package/build instructions are recorded by the earlier dependency
setup. See the repository NOTICE and retained GPL-2.0 text; if redistributing
compiled kernel, guest or rootfs products, retain their corresponding full
sources and licenses.

## Timing and interpretation

The operation gets one 16 ms budget from its first SCL hold. Initial approvals
arrive at 1 ms, 14.5 ms, and (healthy only) 15 ms. The stale approval starts at 34 ms;
rearm starts at 36 ms, and the retry gets each approval 100 us after its physical
hold. The digital controller waits for actual SCL release and samples actual
SDA. A NACK maps to `-EIO` in this virtual adapter and reaches the real Linux
ioctl as errno 5. Different physical controller drivers can report a different
error or impose a shorter stretch timeout.

The chip clock advances during explicit simulated I/O and idles. Waiting for
QEMU, the userspace broker or local socket IPC consumes no simulated time.
Thus this demonstrates recovery through a real software stack with explicitly
modeled bus timing, not calibrated Linux wall-clock timing or an actual board.
Power and the chip clock must remain present when the approval process exits.
There are no SDF delays, electrical measurements or silicon results.

## Recorded result and archive check

Execution source `e31d99e357cd1edda4d105aff13cb05ea14cb524` produced two passing
Linux cases and their two isolated references. Fault release occurred at
16.000050 ms after the first hold; the application received `EIO`, then retried
successfully after rearm. Both active UART traces exactly match their reference,
with at least 779 complete frames each. The independent observer rejected all
22 corrupted-evidence controls. These are evidence checks, not additional
Linux boots. Earlier failed attempts remain in the separate history packet.

From the checkout containing `results/stalled_host_linux_evidence.tar.gz`,
Python's standard library is sufficient to restore and repeat the observer:

```sh
python3 -B tools/stalled_host_linux_evidence.py verify \
  --archive results/stalled_host_linux_evidence.tar.gz \
  --index results/stalled_host_linux_evidence_index.json \
  --destination build/stalled-linux-restoration-new
```

The destination must not already exist. Verification checks all retained file
identities and repeats the wire/Linux observer and all 22 controls using the
frozen source. It does not boot Linux, simulate RTL or verify omitted binaries.
Use trusted project packets: the command executes the retained Python observer.
[Results](../../results/stalled_host_linux.json) and the
[review](../../docs/archive/notes/stalled-host-linux-review.md) explain the evidence and limits.
This result section and the archive utility were finalized after execution;
the measured README and all executed files remain in the frozen snapshot.
