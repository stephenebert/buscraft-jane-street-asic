# Reproduce a pulse requirement from clean checkouts

This procedure uses the history and evidence archives of the private engineering repository. To check the pulse cases rerun on the submitted 50 MHz design, use the [historical replay download](historical-replays.md#check-the-recordings).

Use two checkouts: a pinned historical release builds and qualifies the Linux
dependencies; the current committed source executes the Buscraft recipe.
The dependency builder's historical circuit results are not Buscraft results.
This procedure leaves the Buscraft baseline and earlier observations unchanged.

## Prerequisites

Use a full-history, clean committed clone, Python 3.10+, Bash, Git and local
Docker Desktop. The qualified host is Apple-silicon macOS with Linux ARM64
containers. Allow at least 10 GB free disk, 6 GB Docker memory and six CPUs.
The kernel build and historical dependency qualification can take substantially
longer than the three pulse cases. Network access is needed for public pinned
dependencies; experiment execution is offline. No physical board or paid
GitHub service is needed.

Both destination checkouts and output directories must be new. Keep failures
and use a new run name for another attempt. From the repository root:

```sh
pulse_project=$(pwd)
pulse_source=$(git rev-parse HEAD)
pulse_run="$pulse_project/build/pulse-clean-01"
mkdir -p "$pulse_run"
git clone --no-hardlinks "$pulse_project" "$pulse_run/dependency-source"
git -C "$pulse_run/dependency-source" config core.hooksPath /dev/null
git -C "$pulse_run/dependency-source" remote remove origin
git -C "$pulse_run/dependency-source" checkout --detach \
  c23ef8aecb6926b8cb5cf50fa44df7f374e9a855

# Reconstruct the qualified dependency tree using commits in this repository.
git -C "$pulse_run/dependency-source" restore \
  --source aed219a38ed61dc7d4c8dc40c9258696d71f0c0e --staged --worktree -- \
  experiments/asic_board_loader/prepare_sdk.py \
  experiments/linux_integration/prepare_sources.py \
  experiments/release_integration/README.md \
  experiments/release_integration/run.py \
  experiments/release_integration/source_cache.py \
  test/test_cached_linux_recovery.py \
  tools/check_race_window_dependencies.py \
  tools/recover_linux_dependencies.py
git -C "$pulse_run/dependency-source" restore \
  --source c43be0e58f8903d594e1ff5b744406cc63d5e6b8 --staged --worktree -- \
  experiments/linux_host_kernel_test/guest.c
pulse_dependency_tree=$(git -C "$pulse_run/dependency-source" write-tree)
if [ "$pulse_dependency_tree" != "d524c2d8b1a6525facaab395091a525fa873d656" ]; then
  echo "Dependency source tree differs; stop before building" >&2
  exit 1
fi
git -C "$pulse_run/dependency-source" \
  -c user.name="Buscraft reproduction" \
  -c user.email="reproduction@example.invalid" \
  -c commit.gpgsign=false commit \
  -m "Prepare qualified Linux dependency sources"
git -C "$pulse_run/dependency-source" rev-parse HEAD
git -C "$pulse_run/dependency-source" rev-parse 'HEAD^{tree}'
git clone --no-hardlinks "$pulse_project" "$pulse_run/current-source"
git -C "$pulse_run/current-source" config core.hooksPath /dev/null
git -C "$pulse_run/current-source" remote remove origin
git -C "$pulse_run/current-source" checkout --detach "$pulse_source"
```

The clone commands copy committed files, not uncommitted edits or earlier
build directories. The release wrapper rejects dirty source. Removing the
local-clone remote prevents an accidental push; it does not affect the main
repository's privacy or remote.

## Build and qualify fresh dependencies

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
[Linux dependency runner](../experiments/release_integration/README.md).

```sh
cd "$pulse_run/dependency-source"
./demo/submission/run.sh --fresh-runtime \
  --output "$PWD/build/consolidated-fresh-01"
```

Run this historical wrapper from the prepared dependency tree above. Do not run it on
the current Buscraft source or mistake its nine legacy reviewer chapters for
current-circuit qualification. It also executes the full historical Linux
qualification needed by the dependency provenance checker. Packaging the
historical release is unnecessary.

This rebuilds both runtime images with Docker layer caching disabled, fetches
pinned sources afresh, compiles the kernel in a new empty volume and rebuilds
the driver modules against it. The pinned base-image blobs may already be cached.
The simulator toolchain is the pinned prebuilt OSS CAD suite freshly installed
into the runtime; the simulator itself is not compiled from source. Linux
compilation uses a writable disposable clone for generated products and checks
tracked source bytes afterward. The original dependency checkout is unchanged.

Proceed only after `completion.json` reports `status: passed`. Its neighboring
`runtime-binding.json` supplies `linux_image`; `lifecycle.json` supplies
`kernel_volume`. The artifact directory is `linux-build/linux-integration-01`.
The completion record binds the Linux report and source-to-binary provenance,
not merely a collection of self-reported executable hashes.

## Run the current recipe using those new dependencies

The following reads actual identities from the new completed build. It does
not use the developer's old image ID, kernel volume or artifact directory.

```sh
cd "$pulse_run/current-source"
python3 -B - "$pulse_run/dependency-source/build/consolidated-fresh-01" <<'PY'
import json
from pathlib import Path
import subprocess
import sys

dependency = Path(sys.argv[1]).resolve()
read = lambda name: json.loads((dependency / name).read_text())
completion = read('completion.json')
if completion.get('status') != 'passed':
    raise SystemExit('Dependency qualification did not pass')
runtime = read('runtime-binding.json')['linux_image']
volume = read('lifecycle.json')['kernel_volume']
command = [
    'bash', 'experiments/short_pulse_linux/reproduce_recipe.sh',
    '--recipe', 'experiments/short_pulse_linux/example_recipe.json',
    '--runtime-image', runtime, '--kernel-volume', volume,
    '--artifacts', str(dependency / 'linux-build/linux-integration-01'),
    '--dependency-binding', str(dependency / 'completion.json'),
    '--output', 'build/reusable-clean-01', '--jobs', '2',
]
raise SystemExit(subprocess.run(command).returncode)
PY
```

**Exit 2 is the intended result for this example.** It deliberately requires
one notification for an early 1500 us pulse; the source/model prediction is
zero. The early 1800 us case requires one notification and is predicted to
meet that requirement. The late old-driver case is explicitly observed-only.
Usage and preflight errors can also return 2. Never interpret exit 2 alone
as a successful rehearsal: inspect `audit.json`,
`report.md`, `controls.json` and the raw logs. Require three qualified cases,
the specifically declared 1500 us mismatch, the matched 1800 us requirement,
and three complete UART trace comparisons. All controls must pass. Retain any
different outcome rather than changing the recipe after execution.

The reusable runner mounts current source, dependencies and kernel volume
read-only and writes only its new output directory. It freezes the recipe,
expanded plan, firmware, source and binary identities before execution, checks
them afterward, and preserves both qualification and requirement outcomes.

To test your own supported requirement, use the [recipe creation CLI](../experiments/short_pulse_linux/README.md#check-another-timing-requirement)
and pass that file as `--recipe`. The peripheral, historical driver choices,
register-read anchor, clock and bus timing remain fixed. This is simulation
with an explicit digital model, not a physical pulse-width guarantee.

## Retain the evidence

Keep the dependency wrapper's launch/phase logs, `declaration.json`,
`runtime-binding.json`, `lifecycle.json`, `completion.json` and the qualified
Linux report/provenance. Keep the current checkout identity and clean status,
the complete new recipe output and both checkout statuses after execution.
These records distinguish an actual fresh build from instructions for one.
The kernel volume is deliberately retained for audit and subsequent use.

The [review index](submission-index.md) distinguishes fresh simulation
from restoration of prior observations. Existing evidence-verification commands
do not perform this build or these new boots.

## Verified rehearsal

On 2026-10-10, this procedure completed with two separate clean, full-history
local clones. The dependency checkout was
`c23ef8aecb6926b8cb5cf50fa44df7f374e9a855`; the recipe checkout was
`e33eb3da00f7c28ad5b237d333f464c6a1647e96`. Both had no remotes and remained
clean after execution. All 1,624 tracked recipe-checkout files were unchanged.

The historical reviewer completed successfully, followed by all 25 Linux
dependency phases, including source-to-binary provenance. Both runtime images
were rebuilt without layer caching, downloads were fetched afresh, the kernel
was compiled in a new empty volume and the driver modules were rebuilt against
it. The complete dependency
procedure took **55.7 minutes** on the local host; the new three-case recipe
run took **2.7 minutes**. These are observed wall times, not performance claims.

| Case | Declared notification requirement | Observed | Outcome |
| --- | --- | --- | --- |
| Repaired driver, 10 us delay / 1500 us pulse | 1 | 0 | Unmet; retained |
| Repaired driver, 10 us delay / 1800 us pulse | 1 | 1 | Met |
| Old driver, 1300 us delay / 1800 us pulse | None | 1 | Observed only |

All three cases qualified. Concurrent UART output/enable timing matched its
isolated reference in all three cases, with **646 complete frames**; partial
final frames were excluded. All **33 negative and four positive controls**
passed. The runner returned **2** for the retained 1500 us mismatch. This
reproduced the earlier requirement outcomes with fresh dependencies; it did
not make the unmet requirement pass.

The Buscraft RTL still matches baseline
`39baefd6d366a2acd9d109141b951e8599530738`. The original ZIP, fixed pulse plan,
example recipe and earlier result archives were unchanged. No hardware,
firmware or test requirements were changed for this rehearsal.

Two tracked packets retain the evidence:

- [Setup summary](../results/short_pulse_clean_setup.json) and
  [restoration receipt](../results/short_pulse_clean_setup_verification.json):
  108 files recording build commands, phase logs, sanitized runtime/container
  identities, source provenance, clean-checkout receipts and their association
  with the new pulse run.
- [Fresh pulse summary](../results/short_pulse_clean.json) and
  [restoration receipt](../results/short_pulse_clean_verification.json):
  155 files, including 99 frozen source files and the raw three-case Linux/UART
  observations. Restoration independently re-audited those observations and
  preserved the mismatch.

Run these three checks from the engineering checkout that contains both evidence packets and the historical submission index.

```sh
python3 -B tools/short_pulse_clean_setup_evidence.py verify
python3 -B tools/short_pulse_recipe_evidence.py verify \
  --summary results/short_pulse_clean.json
python3 -B tools/check_submission_index.py
```

These commands check retained evidence, not fresh execution. Runtime images,
kernel archives and generated boot binaries remain local; restoration cannot
recheck their omitted bytes. The original full execution audit checked them.
The setup verifier does not re-audit the legacy raw observations or the new
pulse wire data; the separate pulse verifier performs the latter check.
Receipts and hashes are local evidence, not external attestation. The result
adds no SDF, board or silicon measurements and does not extend Buscraft's
physical qualification.
