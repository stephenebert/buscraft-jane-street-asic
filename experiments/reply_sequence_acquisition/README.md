# Start acquisition after Linux diagnostics

## Check the earlier two-engine 8×4 design

On that routed netlist we booted Linux five times while the other engine
ran UART. The three working runs delivered healthy, fault and recovered
samples after 0, 1 or 7 extra diagnostic reads. The checker caught both
deliberately broken cases and verified 156 UART frames across the five boots.
Follow the [historical 8×4 download and offline verification commands](https://github.com/stephenebert/buscraft-submission/blob/buscraft-review-8x4-2026-11-22-standard/docs/current-release.md#verify-the-november-23-application-results)
to check the released recordings with Python. To run new boots, follow the
[final 8×4 acquisition instructions](../../docs/final-8x4-acquisition.md).

<details>
<summary>Optional history: reproduce the original 6×4 RTL experiment</summary>

The earlier sequence experiment exercised only the buffered application. This
follow-up keeps the real driver probe and all five earlier diagnostic reads.
After diagnostics, one explicit acquisition arm restarts engine zero's firmware
sequence. The application then receives healthy, fault and recovery frames from
one preloaded 84-word program. Engine one's UART keeps its exact timing.

The arm is a guest test-harness request on a separate local virtio-serial channel. It occurs
after the application's existing buffer-enable barrier. The host acknowledges
only after issuing engine-zero STOP and START through the public loader with CS
idle. It does not reload a program, reset the chip, stop UART, or infer readiness
from a read count. The count in the request is checked as an invariant.

Linux runs under QEMU against simulated RTL. The guest test harness fires
the acquisition triggers after the host acknowledges arm. Chip time pauses
during fixture IPC. This is an explicit controller protocol in a digital fixture. A physical
host would need the same acquisition-ready coordination. It does not infer the
meaning of arbitrary Linux reads automatically.

## What was measured

Three complete Linux boots kept the original two sysfs reads and three raw IIO
scans, then performed 0, 1 or 7 additional diagnostic reads. All three produced
the unchanged application's expected rows: 25.25 degrees, open-circuit fault
with no valid temperature, and recovered -10.25 degrees. The public arm lasted
3,975 ns of simulated chip time. Acquisition had no host writes or program
reloads. SO released within 150 ns; peer UART retained exact 64,050/64,075 ns
alternating frame intervals through diagnostics, arm and acquisition.

Missing-arm and no-advance controls used identical guest, kernel, fixture and
application binaries. Both completed Linux execution but produced wrong wire
words and application rows, which the observer rejected. Three copied-evidence
controls rejected a missing arm record, a deleted diagnostic transfer and a
hidden acquisition host transition. See [results](RESULTS.md) and the compact
[receipt](receipt.json).

The first orchestration command exited nonzero because its negative-case
allowlist omitted one expected missing-arm failure. Its raw files and failed
aggregate result are preserved. A separate strict verification of those same
five completed boots passed.

The corrected command then passed from a clean detached checkout at
`b206537893759db7f3a6718292134f80ce27a1a4`. All five Linux boots ran again,
and the ordinary verifier passed without `--review-completed-attempt`.
All five public traces matched the earlier observations byte for byte; all
2,617 tracked files remained unchanged. A separate raw review checked the
captured sources, actual boot payloads, SPI words, arming commands and UART.
The [clean-run receipt](../../results/acquisition_clean_reproduction_20261031.json)
records this execution. Runtime, kernel and module were verified cached inputs;
the guest and application were freshly compiled.

## Fresh-runtime result

The same five-boot experiment passed from clean source `7a147a0` after two
no-cache runtime builds. The qualified image differs from the old cached image;
all five public traces still match byte for byte. Three positive cases passed,
both faulty cases and all three evidence alterations were rejected, and 16
focused runtime tests passed. The canonical run used Python 3.12.14 and left
all 2,624 tracked files unchanged. See the [fresh-runtime results](RESULTS.md).

The three packet checks below require the original 6×4 archives in
`results/`. This checkout includes the [filenames and expected hashes](../../tools/check_acquisition_packet.py)
and [clean reproduction record](../../results/acquisition_clean_reproduction_20261031.json),
but omits those archives.

From the root of `main`, check the saved 6×4 result with Python 3.11+:

```sh
python3 -B tools/check_acquisition_packet.py \
  --packet fresh-runtime --output build/acquisition-fresh-review
```

The checker pins the archive SHA-256 outside the archive, rejects unsafe members,
checks the complete file manifest and uses the verifier in this repository.
It never executes the verifier captured in the archive. Use a new output directory.

Expect `"status": "passed"`, five cases, three observer controls and a
`runtime_verification` record. The archive contains 344 manifest-listed files,
plus the manifest: source, runtime build receipt and logs, boot archives,
compiled simulators and raw observations. Only five redundant expanded rootfs
trees are omitted. A separate extraction passed this ordinary verification.
This checks recorded evidence; [build a fresh runtime](#build-a-fresh-runtime)
and execute the full command below to run the experiment again.

## Check the clean rerun with Python

From the repository root, use a new output directory:

```sh
python3 -B tools/check_acquisition_packet.py \
  --packet clean --output build/acquisition-clean-review
```

This enforces the pinned archive hash and all 323 manifest entries before
checking its observations.

Expect `"status": "passed"`, five verified cases and three observer controls.
This verifies saved observations, boot payloads and source bindings; it does
not execute Linux or simulate the chip. A fresh extraction passed this ordinary
verifier without a review override.

## Inspect the earlier failed packet

The original `results/reply_sequence_acquisition_20261030_evidence.tar.gz`
has SHA-256
`b764bc64154f8de3c6c2857e02e0c153bc71f01ed34377d722576ddcd27146ca`.
It contains the five completed boots, the original failed aggregate, exact
initramfs payloads, raw traces and a separate copy of the final review tools.
The [package receipt](package_receipt.json) records all 426 files and the restored
verification. Expanded boot trees and compiled simulator executables are omitted;
their boot archives, source and build commands remain.

```sh
python3 -B tools/check_acquisition_packet.py \
  --packet retained-attempt --output build/acquisition-review
```

This command checks saved observations using Python alone; it does not boot Linux.

## Run again

Use the same qualified offline dependencies described in the
[sequence Linux experiment](../reply_sequence/linux/README.md#reproduce-from-any-checkout):
`binaries/{Image,config,kernel_fixture.ko}` and the pinned application `utility/`
directory. Both saved-run archives include this `dependencies/` directory.

### Build a fresh runtime

Use Python 3.11+, Docker on your own machine and Linux ARM64 container support.
The measured host is ARM64; another host needs working ARM64 emulation. Allow
3 GiB for the application container. The `docker` executable must be on PATH.
Runtime construction needs network access. Linux execution is offline and uses
no kernel-build volume.

The runner checks the 6×4 RTL hashes. From the root of your full Buscraft
clone, create a worktree in an unused sibling directory. Commit `0f9fda9`
contains the matching RTL, runtime recipes and E51 packet checker. Extract
the kernel and module in that worktree before building the runtime:

```sh
git worktree add --detach ../buscraft-e51 0f9fda917b2fe96e9977f97894991758e7e45c3a
cd ../buscraft-e51
python3 -B tools/check_acquisition_packet.py \
  --packet fresh-runtime --output build/acquisition-fresh-review

python3 -B tools/build_buscraft40_runtime.py \
  --output build/acquisition-runtime-fresh

python3 -B experiments/reply_sequence_acquisition/run.py \
  --dependencies build/acquisition-fresh-review/fresh-runtime-01/dependencies \
  --runtime-receipt build/acquisition-runtime-fresh/runtime.json \
  --output experiments/reply_sequence_acquisition/evidence/fresh-runtime-01
```

The runtime builder performs two no-cache builds from the pinned base, signed
Debian snapshot and hash-checked tool downloads. Keep its entire output
directory, including recipes, logs and `runtime.json`. The acquisition runner checks that
receipt against the live image, layer ancestry and installed tool versions.
A newly built image may have a different ID from ours. Only an image qualified
by the receipt is accepted; there is no arbitrary image override.

The acquisition packet retains a copy of the runtime build receipt and its
supporting files. Its Python-only verifier can check that binding after the
packet is moved to another directory, without Docker. A receipt identifies the
recorded local build; it is not independent remote attestation.

The runtime builder defaults to `~/.docker/run/docker.sock`. If your engine uses
`/var/run/docker.sock`, add `--docker-endpoint unix:///var/run/docker.sock` to the
build command and `--socket /var/run/docker.sock` to the acquisition command.
The runner uses `/var/run/docker.sock` when it is a socket, otherwise
`~/.docker/run/docker.sock`. Set both overrides explicitly when the engine uses
another socket. Both must address the same local Docker engine. Remote engines
are not accepted.

The runner executes all five boots, independent wire/application audits,
corrupted-evidence controls and boot-payload verification. Every build and run
needs a new output directory. The acquisition output must be under
`experiments/reply_sequence_acquisition/`; the command above satisfies that rule. The guest and unchanged specialized application
are freshly compiled; the supplied kernel and fixture module remain verified
cached inputs. This path does not rebuild Linux itself.

### Retain the earlier cached-runtime option

Run this alternative from the same 6×4 worktree. Omitting
`--runtime-receipt` selects the original exact-image path. It requires
this ARM64 Docker image already installed locally:
`sha256:7d05ca9eaa9251de4bdcc00abf357c9c7e5fa8b860bbc763aa0a2d416decb21e`.
The runner checks that image ID, never pulls an image and disables networking:

```sh
python3 -B experiments/reply_sequence_acquisition/run.py \
  --dependencies /absolute/path/to/qualified/dependencies \
  --output experiments/reply_sequence_acquisition/evidence/reproduction-01
```

That cached path passed from clean source `b206537`. Its original packet and
verifier remain unchanged. The fresh-runtime option is a separate path; it does
not relabel the earlier run as a fresh dependency build.

To recheck a fresh completed packet without booting Linux again:

```sh
python3 -B experiments/reply_sequence_acquisition/verify.py \
  --input /absolute/path/to/reproduction-01 \
  --output /absolute/path/to/new-verification.json
```

For the retained first packet only, add `--review-completed-attempt`. This checks
the specific aggregate failure and preserves its original statuses. It requires
the already-recorded observer controls; it neither creates them nor edits raw
observations. The verification output can be outside the packet.

The independent observer reconstructs every public SPI word and checks both
clock edges, CS boundaries, bus release, output ownership, input resolution,
public loader requests, reset/enable state and UART timing. The verifier also
opens every initramfs to verify the actual guest, module and application bytes.

## Scope

This runs the real Linux driver and application through the existing synthetic
SPI fixture, using functional RTL at 40 MHz. RTL time pauses during QEMU/IPC
waits. It is not a real-time or physical board test, SDF simulation, sensor
conversion model, or hardware FIFO. The existing production RTL and frozen
engineering baseline were not changed.

</details>
