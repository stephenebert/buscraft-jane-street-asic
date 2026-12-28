# Historical configurable-routing release

For the submitted design, see the [50 MHz review guide](../../docs/reviewer-start.md).

This guide describes `flex-v3`. Each of two engines has 128
instruction words and four logical pins, each configurable to UIO0–7.
Writable routes reserve exclusive output ownership. `info.yaml` selects
`tt_um_stephen_ebert_flex`; the three `src/flex_*.v` files are byte-identical
to the qualified routing candidate. Old releases and their evidence remain
separate; use the exact historical checkout for their original packages.

## Execute the frozen engineering reviewer

Use a clean, committed, full-history checkout with Python 3.10+, Bash, Git and
a local Docker engine. The tested host is Apple-silicon macOS with a Linux
ARM64 container. Allow 10 GB disk, 6 GB Docker memory and six CPU cores.
Dependencies are pinned in `demo/reviewer/runtime-manifest.json`. Setup needs
network access to fetch them; execution runs offline.

Run this archived eight-chapter package from its exact engineering revision,
`39baefd6d366a2acd9d109141b951e8599530738`. Current `main` contains later controller
repairs and does not match the wrapper's frozen migration hashes. Use the
[recipe workflow](../recipe-portable/README.md) for its separately qualified
source revision; do not bypass the frozen checks.

Create a local clone from the root of the private engineering repository `stephenebert/buscraft`.

```sh
mkdir -p build
git clone --no-hardlinks . build/routing-review-source
cd build/routing-review-source
git checkout --detach 39baefd6d366a2acd9d109141b951e8599530738
mkdir -p build
./demo/submission/routing.sh --fresh-runtime \
  --output "$PWD/build/routing-review-new"
```

Keep using this checkout for the release-check and packaging commands below.
The wrapper checks its retained source and migration evidence, clones the
committed source and builds the pinned runtime. `--fresh-runtime` disables
Docker layer caching; pinned base-image blobs may remain cached. The source
mount is read-only and the test container has no network. It does not mount
personal Python environments or previous experiment outputs.

The [eight chapters](../../docs/archive/reviews/routing-reviewer.md) cover routing and ownership,
shared transport, extended instruction addresses, SPI/UART timing on both
engines, and the complete eight-candidate recipe matrix on each engine. Both
recipe chapters use nondefault maps and mask `4`; they execute separately.
Actual failing controls are retained. These are bounded digital checks, not a
human productivity study or physical hardware measurements.

Accept only `host-status.txt` with `status=complete` and `exit_code=0`, and
`result/report.json` with all eight chapters complete on the exact source
revision. View `result/index.html` for the visual demo. The source and physical
bindings inspect retained circuit qualification; they do not rerun placement,
routing or precheck. Board, complete-Linux, race-window and OCaml migration
records are separately identified and are not implicitly rerun by the reviewer.

## Check RTL and the qualified routed netlist

Use the same committed source revision and exact image ID produced above.
The local pinned physical run and PDK models are inputs; this command does not
install a PDK or invoke a new physical flow.

```sh
python3 -B tools/check_routing_release.py \
  --output "$PWD/build/routing-release-checks-new" \
  --physical-run "$PWD/build/pin-routing-physical-02/runs/candidate" \
  --pdk-root /absolute/path/to/pinned/pdk \
  --image sha256:EXACT_LOCAL_REVIEWER_IMAGE_ID
```

Acceptance includes the five expected official test-entry cases on RTL and on
the final netlist: upper-half/final instruction words, stopped-clock reset,
peer isolation, routed output permissions/conflict rejection, and restoration
of default routes after reset. A missing, failed or skipped case rejects the
release. Gate replay uses functional cell models without SDF; extracted static
timing is a separate retained result.

## Package and restore

```sh
python3 -B tools/package_routing_release.py \
  --reviewer-run "$PWD/build/routing-review-new" \
  --release-checks "$PWD/build/routing-release-checks-new" \
  --physical-run "$PWD/build/pin-routing-physical-02/runs/candidate" \
  --output "$PWD/build/routing-package-new"
```

Use fresh output directories. Failed attempts stay available and are never
overwritten. The packager checks exact source identities and raw observations,
including expected failures. It exports a full-history Git bundle, reading
snapshot with licenses/notices, reviewer evidence, release-check logs and the
qualified GDS, LEF, netlist, final metrics and extracted timing state. The
inventory records the hash and mode of every exported file. If the hashes
change when you regenerate physical files, qualify those files again before
using them as replacements.

Packaging restores the archive and Git bundle into fresh directories and
re-audits retained evidence against the restored source. It does not rerun
simulators during restoration. To independently repeat that integrity audit:

```sh
python3 -B tools/package_routing_release.py \
  --verify-archive /absolute/path/protocol-emulator-flex-v3-COMMIT.zip \
  --output "$PWD/build/routing-restoration-new"
```

Successful packaging and restoration report `status=passed`. Checksums provide
integrity, not a third-party signature. A recipient who wants fresh execution
runs `demo/submission/routing.sh` from the restored committed checkout.

## Scope

The hardware matches the physically qualified routing circuit; these reviewer
and release commands execute the frozen engineering revision. Separate
migration receipts identify their actual test sources and binaries. They do not
become fresh executions merely because they are copied into the release.

The physical evidence is a local pinned flow and official precheck, with
nominal extracted RC, three PVT cell corners and generic I/O constraints.
The retained LVS is DEF/LEF-based; it is not transistor-level LVS extracted from
GDS. No assembled board, package/pad characterization, power-integrity study or
manufactured-chip operation is established. Confirm the delivered board and
pad limits before physical bring-up.

All commands operate locally. They neither publish the private repository nor
submit the competition entry, use SSH, or enable paid GitHub services.
