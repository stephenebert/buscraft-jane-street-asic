# Arm before Linux initializes its peripheral

This experiment asks whether a developer can arm the short-pulse test before
driver setup, leave it running through unrelated bus traffic, and still target
the first INTFA read while the other engine transmits UART. The contract and
stopping rule are in the [predeclared plan](../../docs/archive/plans/preinit-pulse-plan.md).

Buscraft RTL and its existing 64-word pulse firmware are unchanged. Tempo uses
its pinned RTL and a native 64-word recovery program, alongside its existing
53-word UART program. The compact parser shares byte reception across header
phases, recognizes an address-only STOP, and confirms idle SDA after SCL rises
before accepting START. The earlier comparator remains
unchanged under `experiments/short_pulse_comparison`; failures of that earlier
firmware are not evidence that Tempo hardware cannot do the task.
The intermediate 61-word port and its failed first-target case are retained
in `tempo_program_v1.py` and the candidate-v1 evidence archive. The 64-word
count applies to the declared 10 us / 1800 us case, not every timing pair:
for example, 2000 us / 2000 us exceeds this port's capacity and is rejected.

The wire matrix prepends eleven captured Linux configuration writes, then one
of seven specified background histories. Each has a target-present and an idle
suffix. The target suffix retains the entire prior post-arm bus recording,
including later reads; the contract requires one pulse at the **first** target.
Both chips get identical external inputs. Each of 28 busy runs has its own
isolated UART reference: 56 simulations in total. No loader activity occurs
after arming. The pin observer checks the input identity, bus anchor, pulse,
ownership and every complete UART frame, then checks deliberately corrupted
copies of the evidence.

A separate four-boot Linux matrix connects each chip to the same digital
MCP23017 model, complete repaired driver, real kernel interrupt handling and
application. Both engines are armed before the bridge accepts its first Linux
request. The later guest `arm` request only checks configuration and readiness;
it cannot reload or rearm the chip. Each chip gets a pulse case (expected one
notification) and a firmware-only no-event case (expected zero). These boots
confirm normal startup; the seven additional backgrounds belong to wire
qualification and are not claimed as seven live Linux boots.

## Run the wire comparison

Use Python 3.10+ and the immutable local ARM64 runtime from the
[clean dependency procedure](../../docs/short-pulse-clean-dependencies.md).
The recording and pinned Tempo sources are also available in the previous
comparison's [restorable evidence](../short_pulse_comparison/README.md).

```sh
python3 -B -m experiments.preinit_pulse.run run \
  --phase measured \
  --recording RECORDING/complete_fix-required-1800us.json \
  --tempo-root TEMPO/protocol_emulator \
  --output build/preinit-wire-new
python3 -B -m experiments.preinit_pulse.run audit \
  --output build/preinit-wire-new
```

Paths above are placeholders for restored local files. The runner verifies
the recording and Tempo source hashes, refuses an existing output directory,
freezes all programs and inputs before execution, disables container networking
and checks preserved baseline files afterward. Its `--engineering-prefix`
and `--candidate legacy` switches are limited to engineering runs; they cannot
silently narrow the measured matrix.

## Run complete Linux confirmation

Reuse the qualified kernel/module artifacts and the byte-identical fixture
built by the clean dependency procedure. The retained `guest.c` differs from
the original guest only in its wall-clock timeout: 3,600,000 ms instead of
120,000 ms. Both chips run the same rebuilt guest. Its 1,000 queries and 5 ms
of query-driven model time are unchanged. `prepare` checks and copies
the selected binaries and freezes all four cases before execution:

First build the guest inside the fixed runtime, with this checkout read-only
at `/work`, a new directory at `/out`, and container networking disabled:

```sh
python3 -B /work/experiments/preinit_pulse/build_guest.py
```

The output is `guest`, `build-receipt.json`, `build.log` and `source.diff`.
Then prepare on the host:

```sh
python3 -B -m experiments.preinit_pulse.linux_run prepare \
  --output build/preinit-linux-new \
  --artifacts KERNEL_ARTIFACTS/linux-integration-01 \
  --fixture REUSABLE_RUN/kernel_fixture.ko --guest PREINIT_GUEST/guest \
  --guest-build-receipt PREINIT_GUEST/build-receipt.json \
  --tempo-source TEMPO/protocol_emulator \
  --runtime-image sha256:001a5f02271f00a6b9dc994eac27a76957695e1c2fa6b195137a0df80e32a97e \
  --dependency-binding DEPENDENCY_RUN/completion.json
```

Inside that exact local runtime, with networking disabled, mount the prepared
`source` read-only at `/work`, the prepared run read-write at `/out`, and the
kernel artifact directory read-only at `/artifacts`. Set `PYTHONPATH=/work`,
`PYTHONDONTWRITEBYTECODE=1` and run:

```sh
python3 -B -m experiments.preinit_pulse.linux_run run \
  --output /out --artifacts /artifacts --jobs 2 --timeout 3600
```

Retain `freeze.json`, commands, raw observations, console logs, per-case
execution receipts and the resulting audit, including discrepancies. This
uses a local CPU simulator; it does not need SSH or a GPU. Model time advances
during explicit I/O and declared idle clocks, not while Linux waits on IPC.
The larger wall-clock allowance accommodates a slow local simulation and does
not change the bus timing or the application observation window.
Neither stage supplies SDF delays, board measurements, silicon validation,
developer preferences or a proof of architectural superiority.

## Restore the wire evidence without a simulator

```sh
python3 -B -m experiments.preinit_pulse.evidence verify \
  --archive results/preinit_pulse_evidence.tar.gz \
  --output build/preinit-restored-new
```

The verifier checks the packet and frozen inputs, normalizes the retained raw
CSV again, regenerates the declared external stimuli and re-runs the observer
and its rejection controls. It does not execute the chips. Hashes establish
internal consistency, not an independent signature. Use only trusted source
packets: re-auditing executes their retained Python observer.

The complete Linux packet has a separate verifier:

```sh
python3 -B -m experiments.preinit_pulse.linux_evidence verify \
  --archive results/preinit_linux_evidence.tar.gz \
  --output build/preinit-linux-restored-new
```

It rechecks the retained boot archives, guest/modules, public program loading,
kernel console, peripheral effects and pin observations. It does not rerun
Linux or recheck the external kernel Image, which is bound by the execution
receipt but not bundled. Inventoried BusyBox links and generated simulator
files are omitted. Incomplete Linux attempts are separately marked packets;
they cannot pass the complete-matrix verifier.
