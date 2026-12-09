# Run the Linux recovery demonstration

The entry command connects a real Linux I2C application to the simulated
Buscraft target, closes the approval connection during a transaction, and
checks error delivery, stale-command rejection and a successful retry while
UART continues. It also runs a healthy control and isolated UART references.
The [experiment review](stalled-host-linux-review.md) explains the mechanism
and the limits of the virtual adapter.

From a clean, committed checkout, after the dependency build below passes:

```sh
bash experiments/stalled_host_linux/reproduce.sh \
  --dependency-release /absolute/path/to/consolidated-fresh-01 \
  --output build/recovery-review-01
```

The output directory must be new. The command discovers the immutable runtime
image, kernel build volume and artifacts from the completed dependency release.
It checks their provenance, builds the repaired virtual adapter against that
kernel, then runs the existing fixed plan and independent observation checks.
It does not change the RTL, target firmware, UART firmware or acceptance rules.

Open `report.md` in the new output for the verdict and case summary.
`receipt.json` and `commands.json` identify the source, dependency checks and
executed commands. An error exits nonzero and retains its logs; use a new
output directory for another attempt.

The dependency build is a separate prerequisite. Reusing an accepted build
gives new experiment execution with existing dependencies. Following the full
procedure below also tests rebuilding those dependencies. Neither mode is a
physical hardware test.

The unchanged inner runner describes its runtime as cached and says that it
does not build dependencies. That describes the experiment step: it consumes
the supplied image. The outer build and launch receipts establish whether
that image and kernel were freshly built for this rehearsal.

## Build dependencies and run from two clean checkouts

Use a full-history clone with Python 3.10+, Bash, Git and local Docker Desktop.
The documented host is Apple-silicon macOS using Linux ARM64 containers.
Allow at least 10 GB disk, 6 GB Docker memory and six CPUs. Dependency setup
downloads pinned public sources; experiment execution uses no network.
The earlier dependency rehearsal took about 56 minutes on this host.

Use new directories and retain failed attempts. From the repository root:

```sh
recovery_repo=$(pwd)
recovery_commit=$(git rev-parse HEAD)
recovery_work="$recovery_repo/build/recovery-clean-new"
mkdir -p "$recovery_work"
git clone --no-hardlinks "$recovery_repo" "$recovery_work/dependency-source"
git -C "$recovery_work/dependency-source" config core.hooksPath /dev/null
git -C "$recovery_work/dependency-source" remote remove origin
git -C "$recovery_work/dependency-source" checkout --detach \
  c23ef8aecb6926b8cb5cf50fa44df7f374e9a855

# Reconstruct the qualified dependency tree using commits in this repository.
git -C "$recovery_work/dependency-source" restore \
  --source aed219a38ed61dc7d4c8dc40c9258696d71f0c0e --staged --worktree -- \
  experiments/asic_board_loader/prepare_sdk.py \
  experiments/linux_integration/prepare_sources.py \
  experiments/release_integration/README.md \
  experiments/release_integration/run.py \
  experiments/release_integration/source_cache.py \
  test/test_cached_linux_recovery.py \
  tools/check_race_window_dependencies.py \
  tools/recover_linux_dependencies.py
git -C "$recovery_work/dependency-source" restore \
  --source c43be0e58f8903d594e1ff5b744406cc63d5e6b8 --staged --worktree -- \
  experiments/linux_host_kernel_test/guest.c
recovery_dependency_tree=$(git -C "$recovery_work/dependency-source" write-tree)
if [ "$recovery_dependency_tree" != "d524c2d8b1a6525facaab395091a525fa873d656" ]; then
  echo "Dependency source tree differs; stop before building" >&2
  exit 1
fi
git -C "$recovery_work/dependency-source" \
  -c user.name="Buscraft reproduction" \
  -c user.email="reproduction@example.invalid" \
  -c commit.gpgsign=false commit \
  -m "Prepare qualified Linux dependency sources"
git -C "$recovery_work/dependency-source" rev-parse HEAD
git -C "$recovery_work/dependency-source" rev-parse 'HEAD^{tree}'
git clone --no-hardlinks "$recovery_repo" "$recovery_work/current-source"
git -C "$recovery_work/current-source" config core.hooksPath /dev/null
git -C "$recovery_work/current-source" remote remove origin
git -C "$recovery_work/current-source" checkout --detach "$recovery_commit"

cd "$recovery_work/dependency-source"
./demo/submission/run.sh --fresh-runtime \
  --output "$PWD/build/consolidated-fresh-01"
```

The source-preparation commands above reconstruct the complete dependency tree
`d524c2d8b1a6525facaab395091a525fa873d656` from commits available in this repository.
The local commit makes the checkout clean for the release wrapper. Its commit
ID can vary with metadata; retain the printed commit and the fixed tree ID.
No local-only development reference is needed.

This tree adds checksum-verified source-cache support and the clock-helper
repair. The earlier helper printed to the serial console after sampling the
clock, which could consume the unchanged 19 ms test lease before the ioctl.
The repair removes that successful-print delay, keeps clock-error handling,
and changes none of the 20 functional checks or deadline rejection rules.

On October 27, this exact tree passed all 25 dependency phases with newly built
kernel, modules and guest programs. That run reused an immutable runtime and
verified cached source bytes, with two CPUs and offline acquisition. It was
not a new test of rebuilding the runtime images or downloading all inputs.
The full fresh-runtime command shown here remains the build path; the original
October 10 fresh-runtime results are recorded separately below. Existing
source-cache recovery instructions are in the
[Linux dependency runner](../../../experiments/release_integration/README.md).

Proceed only when that command succeeds and its `completion.json` records
`status: passed`. The historical release rebuilds both runtime images without
Docker layer caching, downloads pinned sources, compiles the kernel in a new
volume and qualifies the dependencies. Pinned base-image blobs may remain
cached. The simulator suite is a pinned prebuilt download, not a compilation
of the simulator from source. Its historical circuit tests are not new
Buscraft physical qualification. The [dependency guide](../../short-pulse-clean-dependencies.md)
describes these steps and the retained build receipts.

Then run the current recovery source:

```sh
cd "$recovery_work/current-source"
bash experiments/stalled_host_linux/reproduce.sh \
  --dependency-release "$recovery_work/dependency-source/build/consolidated-fresh-01" \
  --output build/recovery-review-01
```

Both clones have no remote; the main repository's visibility is unchanged.
The wrapper requires committed source and keeps its output separate from the
unchanged Buscraft release and earlier evidence. Keep the complete dependency
output, kernel volume and recovery output for inspection.

## Interpret the result

Success requires both planned Linux cases, both UART reference comparisons,
the public-pin recovery checks and all corrupted-observation controls to pass.
The application must receive an I/O error in the lost-approval case and
complete its retry after rearm; the healthy case must complete both transfers.
A runtime or prerequisite failure is not a successful demonstration.

The modeled chip clock and independent bus controller continue when the
approval client closes. QEMU or local IPC waiting does not advance chip time.
The adapter maps a sampled NACK to `EIO`; another controller can use a different
error or impose a shorter stretch timeout. This target implements controlled
ACK decisions, not MCP23017 registers or storage. No SDF delay, board measurement
or manufactured-silicon result is added by this run.

Restoring the [earlier evidence packet](../../../experiments/stalled_host_linux/README.md#recorded-result-and-archive-check)
checks recorded observations. It does not execute this entry command, rebuild
dependencies or start Linux.

## Verified fresh rehearsal

The original full procedure passed on 2026-10-10. The dependency checkout was
`c23ef8aecb6926b8cb5cf50fa44df7f374e9a855`; the clean recovery checkout was
`896934c6304dca89d082ebb9a4922c88e9a0f0d5`. Both had no remotes and remained
clean. The new command checked all 1,720 tracked recovery files before and
after execution. The original experiment's executed code and fixed plan were
unchanged; its README and the added entry-command files have separate identities.

The dependency build completed its historical reviewer suite and all 25 Linux
qualification phases. It took **28.9 minutes** from declaration to completion.
The recovery entry command then took **22.8 seconds**, including dependency
checks, fixture and guest compilation, two QEMU boots, two isolated RTL UART
references, the observation audit and its controls. These are recorded wall
times on this host, not a speed comparison or expected duration elsewhere.

| New Linux case | Initial application result | Final held ACK released after first hold | Retry after rearm |
| --- | --- | ---: | --- |
| Healthy approvals | Success; errno 0 | 15.001050 ms | Success; errno 0 |
| Approval client disconnects | Failure; `EIO` / errno 5 | 16.000050 ms | Success; errno 0 |

Both complete UART output/enable traces matched their isolated references,
with **779 complete frames per case**. The stale approval did not revive the
expired operation. All **22 corrupted-evidence controls** were rejected;
these are observation-checker controls, not additional Linux boots.
The baseline archive and 627 earlier source/evidence files were unchanged.

The fresh result (`results/stalled_host_linux_clean.json`, not included) links two distinct
packets. The [setup packet](../../../results/stalled_host_linux_clean_setup.json)
retains 124 files binding clean checkouts, fresh build commands, dependency
provenance and the actual recovery launch. The [Linux packet](../../../results/stalled_host_linux_clean_evidence_index.json)
retains 58 source/observation files, including 31 frozen source files. Both
packets were restored and verified. Runtime images, boot binaries and generated
products remain omitted with the stated identity and verification limits.

During export, the setup verifier initially rejected a valid Docker command
because the image ID appears both as the image operand and as a checker
argument. The verifier was corrected to check those positions independently;
three focused controls cover that correction. The executed checkout and
observations were unchanged. The export history (`results/stalled_host_linux_clean_export_history.json`, not included)
retains the failed and successful export attempts, and the packet identifies
the verifier finalized after execution.

To check the retained packets without Docker:

```sh
python3 -B tools/stalled_host_clean_setup_evidence.py verify \
  --summary results/stalled_host_linux_clean_setup.json
python3 -B tools/stalled_host_linux_evidence.py verify \
  --archive results/stalled_host_linux_clean_evidence.tar.gz \
  --index results/stalled_host_linux_clean_evidence_index.json \
  --destination build/recovery-clean-restored-new
```

The first checks the build/launch receipt graph and packet association. The
second re-audits recorded wire/Linux observations and all 22 controls. Neither
command rebuilds dependencies, boots Linux or reruns RTL. These supplements
leave the original release and earlier recovery packets unchanged.
