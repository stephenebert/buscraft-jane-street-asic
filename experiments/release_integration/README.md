# Fresh Linux and board supplement

This orchestrator consolidates the complete Linux driver matrix, corrected MCP
pin profile, physical-host module and Pi device tree checks, manual loader,
continuous-clock controller, and routed/RTL board-delay experiment. It preserves
their existing acceptance criteria and separate scopes. It never opens a serial
port, contacts a remote machine or changes production RTL.

Use the top-level release runner in `demo/submission` for the complete reviewer
packet. That runner records the source commit, builds the pinned reviewer image
and this supplementary image, creates an isolated checkout with no old `build`
directory and a new empty local Docker volume, and retains each phase log. The
new image accepts `--build-arg REVIEWER_IMAGE=FRESH_REVIEWER_TAG`; the outer
runner checks that tag against the exact reviewer image ID before and after
building the extension. The image and kernel build are
Linux ARM64. Docker emulation on another CPU architecture is not qualified.

The container entry points are:

```sh
python -B -m experiments.release_integration.run --prepare
python -B -m experiments.release_integration.run --run --output build/linux-release-01 --runtime-image sha256:ACTUAL_IMAGE_ID
```

Preparation requires network access for pinned public kernel, driver, SDK and
microcotb downloads; it verifies their committed hashes and retains the SDK's
LGPL-2.1 license. Execution runs offline. Mount the isolated checkout at `/work`
and a **new empty** volume at `/kernel-work`. Existing run outputs are refused.
The scripts retain failures; use a new clean checkout and new volume to retry,
rather than deleting failed observations or describing a warm retry as cold.

The fixed `build/linux-integration-01` name is freshly created in that checkout.
It does not refer to the development machine's historical cache. The all-input
historical profile is also rerun so the physical-profile observer can reject it
as a meaningful negative control. The kernel, all complete driver variants,
fixture and guest binaries are built from the freshly downloaded sources.

`build/linux-release-01/report.json` binds all tracked source hashes, the exact
runtime ID supplied by the caller, phase commands/logs, child reports and raw
evidence hashes. Its `child_reports` are exact copied JSON snapshots for the
reviewer page. Raw evidence remains in the original `build/...-release` paths
named by `reports`. A separate provenance observer checks the actual initramfs
members used by all twelve full-driver boots and the separately executed host
module against the newly compiled binaries. It checks the blocked driver's
disassembly and preserves the kernel license text as well.

The source-and-observation distribution may omit newly generated external
ELF/module/initramfs binaries after recording their digests and sizes. Such an
export must identify those omissions rather than claiming to contain a bootable
image. Reproduction downloads the corresponding pinned sources and builds the
binaries. If redistributing binaries instead, preserve all corresponding source
and notices for the kernel, BusyBox, static libc and any other dependencies.

The report does not say an entire physical Pi/USB/ASIC bench was simulated. The
full Linux matrix pauses chip time during host/socket waiting; the independent
continuous-board test has a free-running digital clock with explicit modeled
delays; the board-envelope test uses declared RC/threshold assumptions. None is
a manufactured-silicon test, final shuttle electrical qualification or proof of
developer preference. Fresh build status comes from actual outer-run receipts,
not from the fact that a Docker image has a new tag.

## Recover after a source download failure

`tools/recover_linux_dependencies.py` can reuse the exact local runtime from a
failed consolidated attempt and pinned source bytes from a content-addressed
cache. This is an opt-in Linux-only run, not a fresh consolidated reviewer run.
It uses a new checkout and empty kernel volume and repeats all 25 engineering
phases, including source-to-booted-binary checks. The earlier failed attempt and
its completed reviewer observations remain separate.

```sh
python3 -B tools/recover_linux_dependencies.py \
  --prior-run /absolute/path/to/failed-consolidated-run \
  --source-cache /absolute/path/to/pinned-source-cache \
  --output /absolute/path/to/new-linux-recovery
```

Each cache filename is the expected source SHA-256, and its bytes are verified
before use. The pinned Linux archive must be present. Other missing inputs use
the existing pinned public URLs. Individual input receipts record cache reuse
or download; the new v2 report always sets `fresh_source_downloads` to false.
The runtime is recorded as reused in this recovery. Kernel, modules, fixtures
and guests are still rebuilt. The original default fresh workflow remains
strict and does not accept cached-source receipts under its original schema.
The recovery completion is accepted only through the explicit dependency
checker path; it is not interchangeable with the consolidated package.
