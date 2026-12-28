# Reproduce the two-engine release

> For the submitted design, see the [50 MHz review guide](../../docs/reviewer-start.md).
> This guide covers the private engineering repository `stephenebert/buscraft`
> at `b352ee58c043d0c8842faf3f10698f24f0f1e8c2`. The [routing upgrade](ROUTING-README.md) came later.

In `flex-v2`, each engine has 128 instruction
words and four fixed protocol pins. `info.yaml` selects
`tt_um_stephen_ebert_flex`; the three `src/flex_*.v` files are byte-for-byte
copies of the physically qualified RTL. The earlier single-engine release,
its source files and its evidence remain available in Git history.

## Run the fixed-bank reviewer demo

Use a clean, committed, full-history checkout. Python 3.10+, Bash, Git and local
Docker are required. The tested host is Apple-silicon macOS with a Linux ARM64
container. Allow at least 10GB disk, 6GB Docker memory and six CPU cores.
Dependencies are pinned in `demo/reviewer/runtime-manifest.json`; setup needs
network access if those dependencies are not already cached.

```sh
./demo/submission/flex.sh --output "$PWD/build/flex-review-new"
```

The runner makes an isolated clone at the current commit, builds the pinned
runtime, then executes six chapters with networking disabled and source
mounted read-only. It does not mount the working checkout, previous experiment
outputs or a personal Python environment. By default Docker may reuse cached
layers. For a dependency rebuild with layer caching disabled, add
`--fresh-runtime`; Docker may still reuse pinned base-image blobs.

The six chapters cover architecture and concurrent pin behavior, the shared
host adapter, extended instruction addresses, SPI/UART timing on both engines,
and the recipe regression matrix separately on each engine. Each recipe
chapter executes eight candidates over 120 histories, retaining the flawed
firmware controls. These are bounded digital demonstrations, not exhaustive
verification, a human productivity study or physical hardware measurements.

Acceptance requires `host-status.txt` to report `status=complete` and
`exit_code=0`, and `result/report.json` to report all six chapters complete on
the exact source revision. Read `result/index.html` for the visual demo.
`result/submission-binding.json` checks the promoted source and metadata;
`result/physical-binding.json` binds retained physical evidence. Neither
binding reruns the physical flow.

The original `demo/submission/run.sh` and old packagers preserve the historical
nine-chapter reproduction contract. They are **not the current flex-v2 release
entry point**. Hardware consumers must explicitly select `flex-v2` and the
desired engine. See `docs/flex-migration.md` before connecting a board.

## Check and package the exact release

The release also records the official test entry point on RTL and the retained
routed netlist, plus byte-identity checks of the promoted and qualified RTL.
All checks must use the same committed source revision as the reviewer.
The release-check receipt binds commands, return codes, source and retained
logs; a missing or failed check prevents packaging.

```sh
python3 -B tools/check_flex_release.py \
  --output "$PWD/build/flex-release-checks-01" \
  --physical-run "$PWD/build/flexibility-physical-05/runs/candidate" \
  --pdk-root /absolute/path/to/pinned/pdk \
  --image sha256:EXACT_LOCAL_REVIEWER_IMAGE_ID

python3 -B tools/package_flex_release.py \
  --reviewer-run "$PWD/build/flex-review-new" \
  --release-checks "$PWD/build/flex-release-checks-01" \
  --physical-run "$PWD/build/flexibility-physical-05/runs/candidate" \
  --output "$PWD/build/flex-package-new"
```

The last two input directories contain executed evidence; creating empty
directories or editing reports cannot substitute for the named checks. The
physical input is the earlier qualified local run. A recipient can instead
use the exact checked physical files exported in a release package. Regenerating
physical outputs may produce different bytes and therefore requires a new
qualification record; this packager deliberately refuses silent substitution.
The release-check runner only uses an existing local runtime image and the
qualified functional cell models; it does not install a PDK or claim a fresh
toolchain build. The packager independently reads all three expected raw XML
test cases for both RTL and gates, including failure/skip status.

The package contains:

- A full-history source bundle and a reading snapshot with licenses/notices.
- Fresh reviewer observations, source snapshots, controls and runtime receipts.
- Exact qualified GDS, LEF, routed netlist, final metrics and extracted timing state.
- The committed physical and migration archives, retaining their original identities.
- The final release-check logs and a list of hashes and modes for every exported file.

Packaging restores the archive and bundle into new directories. It verifies
the restored source, reruns the submission/migration integrity checkers, and
re-audits the six chapters' retained observations. To repeat the restoration:

```sh
python3 -B tools/package_flex_release.py \
  --verify-archive /absolute/path/protocol-emulator-flex-v2-COMMIT.zip \
  --output "$PWD/build/flex-restoration-new"
```

Use fresh output names: existing evidence is never overwritten. Successful
packaging and restoration each write `report.json` with `status=passed`.
Checksums establish packet integrity, not a third-party signature.

## What this establishes

The source and fresh digital reviewer evidence agree exactly. The promoted
RTL and physical configuration match the retained qualification. Board,
complete-Linux, race-window, timing and OCaml migration evidence is retained
at its recorded source revision; these are not all newly rerun by this entry
point. A cached-runtime run establishes clean-source execution, not a new
dependency installation.

Physical checks remain the qualified local pinned flow plus official precheck;
packaging does not redo them. The historical physical helper requires its
recorded source revision and retained pinned assets; it does not accept the
promoted configuration in this checkout. The current pinned GDS workflow is
the new-flow entry point. Neither is a fresh-machine toolchain installer. Routed functional
replay has no SDF annotation. Final shuttle/carrier/pad limits, assembled board
measurements and manufactured-chip behavior remain outside this evidence.

All commands operate locally. They do not publish the repository, upload a
release, submit the competition form, use SSH or enable paid GitHub services.
