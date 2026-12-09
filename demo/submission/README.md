# Consolidated reviewer release

> For the submitted design, see the [50 MHz review guide](../../docs/reviewer-start.md).
> This `legacy-v1` guide requires private engineering repository `stephenebert/buscraft`
> at `c23ef8aecb6926b8cb5cf50fa44df7f374e9a855`. The later two-engine
> design has a separate [release workflow](FLEX-README.md).

Run the nine application/firmware chapters and the complete Linux/bring-up
supplement from one exact committed source revision. This is the complete local
reviewer entry point. The older `demo/reviewer/run.sh` still runs its original
nine chapters on their own.

## Prerequisites and execution

The qualified host is Apple-silicon macOS with Python 3.9 or newer, Bash, Git,
and a running local Docker engine using a Unix socket. The containers run Linux
ARM64. Allow at least 10 GB of free space, 6 GB of Docker memory and six CPUs.
Network access is needed for the pinned runtime and public source downloads.

Use a complete clone or restore the release's full-history `source.bundle`.
Commit changes first; a dirty checkout, source ZIP or shallow history is not a
release input. From the repository root:

```sh
./demo/submission/run.sh --fresh-runtime
```

For an explicit output location, add `--output "$PWD/build/consolidated-01"`.
The location must not already exist. The wrapper prints each phase and the
final `index.html` path. Open that page to choose the guided demonstration or
Linux/bring-up evidence. Phase logs stay in the output directory throughout.
The kernel build and many simulation cases can take substantially longer than
the guided walkthrough itself.

Both Docker recipes rebuild with `--no-cache`; the pinned base-image blobs may
already be present in Docker. The derived Linux image is bound to the freshly
built reviewer image. Two clean local clones contain the same source commit.
A new empty Docker volume holds the kernel build. Pinned kernel, driver, SDK
and microcotb sources are downloaded afresh. Experiment execution has no network.
The earlier reviewer mounts its source read-only; the Linux fixture uses a
writable disposable clone for generated compilation products and verifies all
tracked source bytes are unchanged afterward.

Failures and their logs are retained. Fix source, commit it and use a new output
location for another exact-release attempt. Containers are removed on exit;
the newly created kernel volume is retained and identified in `lifecycle.json`.
No historical build volume is reused. This command does not publish or submit.

## Acceptance and packaging

`completion.json` exists only after both groups pass and the original checkout
still matches the tested commit. It binds source, image IDs, reports and landing
page. `linux-build/linux-release-01/report.json` binds all 25 execution phases,
13 child reports, source inventory and raw observations. Its controls reject
missing coverage, failed phases and changed evidence. See the
[acceptance contract](../../docs/archive/notes/consolidated-release-review.md).

To produce a local source-and-observations ZIP, use the exact clean source
checkout that was executed:

```sh
python3 -B tools/package_consolidated_release.py \
  --run /absolute/path/to/consolidated-01 \
  --physical-supplement /absolute/path/to/protocol-emulator-presilicon-supplement-f3789549f08c.zip \
  --output "$PWD/build/consolidated-package-01"
```

The physical companion is the unchanged, previously qualified artifact named
in `results/presilicon_supplement_package.json`; the packager checks its digest.
It is not a fresh physical-design run. The new ZIP preserves the original
nine-chapter package, full Git history and physical companion, then adds the
Linux source/observations and setup receipts. It verifies every ZIP byte, file
mode and CRC and checks a clean restoration of the exact source bundle.

New kernel, module, guest, initramfs and toolchain binaries are omitted, with
hashes/sizes in `LINUX-EXPORT.json`; regenerate them using this recipe. Original
upstream source notices and licenses accompany the included source. This is
not a ready-to-boot Linux image distribution.

## What a pass means

It establishes reproducible digital evidence for the declared cases, including
complete Linux driver/IRQ/application execution, a separately executed host
module, Pi device-tree checks, board-controller RTL tests and a parameterized
board-delay envelope. These remain separate fixtures. It does not establish a
complete physical Pi/USB/RP2350/ASIC system, an arbitrary installed Pi kernel,
final shuttle electrical compatibility, manufactured silicon or developer
preference over capable alternatives.
