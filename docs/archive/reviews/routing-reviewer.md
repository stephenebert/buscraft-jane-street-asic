# Historical configurable-routing release

This review covers the earlier `flex-v3` circuit. Each
of two engines has 128 instruction words and four logical pins. A logical pin
can select any UIO pin; writable descriptors reserve exclusive output ownership.
The [migration guide](../../pin-routing-migration.md) describes the board interface.
The preserved `flex-v2` reviewer and receipts describe fixed banks and remain
separate. Reproduce that historical release from its documented source revision.

For the submitted design, see the [50 MHz review guide](../../reviewer-start.md).
Both historical worktrees below require the private engineering repository
`stephenebert/buscraft`. Start in its root for each command block.

```sh
git worktree add --detach ../protocol-emulator-routing-review \
  39baefd6d366a2acd9d109141b951e8599530738
cd ../protocol-emulator-routing-review
./demo/reviewer/run.sh --hardware-profile flex-v3 \
  --output build/routing-review-new
```

The current checkout stays intact. The recipe chapters retain historical
compiler/auditor source pins, so this full reproduction must use the baseline
above rather than the latest branch.

Add `--fresh-runtime` to rebuild the pinned dependencies without Docker layer
caching. The runner uses local Docker, clones committed source into the evidence
directory, and executes with no network and read-only source. It never tests
uncommitted work. Every output directory must be fresh; failed attempts remain.

## Eight fresh chapters

The top-level `report.json` schema is `routing-reviewer-v1`, hardware profile
`flex-v3`, and successful status `complete`. It records the committed revision,
source manifest, actual container configuration, chapter commands and report
hashes. The source snapshot must be unchanged after execution. The eight chapter
keys are exactly:

| Chapter | Fresh execution and acceptance |
| --- | --- |
| `routing-public` | 151 directed cases; all 64 input and 64 output mappings; public-pin UART decoding on UIO6 and UIO2; 5,000-cycle peer isolation |
| `routing-host` | Seven API scenarios covering validation without I/O, readback, stopped-only configuration, atomic conflict rejection, input-only output masking, readback mismatch and a 2,048-cycle peer comparison |
| `routing-controls` | Original 32-case architecture matrix on routing RTL, including 64-word trigger plus 101-word diagnostic UART; two ownership mutations must fail |
| `host` | Earlier shared-host positive cases and both adapter mutation controls, compiled against promoted routing RTL |
| `isa` | Earlier extended-address assembly checks and lost-JPIN-address-bit control, compiled against promoted routing RTL |
| `timing` | SPI/UART predictions and high-address programs on both nondefault maps, extended ISA checks, wrong physical pin and lost address-bit controls, output-permission counterexample |
| `recipe-engine0` | Eight candidates × 120 histories, logical P0..P3 mapped to UIO6/1/4/3, writable mask `4` |
| `recipe-engine1` | Eight candidates × 120 histories, logical P0..P3 mapped to UIO2/5/0/7, writable mask `4` |

The architecture compatibility fixture is copied before changing its invalid
readback selector from 2 to 6: route selectors 2–5 are now legal. The original
fixture, its frozen RTL and earlier receipts are untouched. The old six-chapter
coverage remains represented: architecture is nested inside `routing-controls`,
with host, ISA, timing and both recipe chapters retained as fresh executions.

The routing public chapter compiles the promoted `src` RTL. The routing host and
mutation scripts retain their frozen experiment paths, whose source bytes are
bound to the promoted qualified candidate before execution. No fixed-bank
functional or physical observation is renamed to count as a routing result.

## Recipe evidence follows the physical wires

Each recipe chapter retains four adaptation examples, the calibration recipe,
the identical repaired HEX supplied externally, the original short-read defect,
and the stale-register control. There are 960 simulated histories per engine:
720 accepted candidate histories, plus 240 histories for two rejected candidates.
The short-read and wrong-pointer controls fail 24 and 66 histories respectively.
The compiler still emits at most 64 words; capacity is not padded into an
application claim.

The independent auditor validates the external recipe and physical mapping,
decodes complete bus frames from raw public-port CSV, checks the first requested
event window, and rejects undeclared physical output enables. Each run records
`hardware_profile`, `engine`, `pin_mapping` and `writable_mask` in its hardware,
execution-bound metadata and final report. Route descriptors are committed and
read back before each case. The stopped peer relinquishes its reservations first.
Each recipe chapter runs independently, rather than claiming concurrent recipes.

For the standalone check, return to the root of the private engineering
repository and select the revision that pins the recipe compiler and auditor.

```sh
git worktree add --detach ../protocol-emulator-qualified-recipe \
  21fdc313170cb52f362061684a56409275f143d5
cd ../protocol-emulator-qualified-recipe
python3 -B tools/qualify_trigger.py --hardware-profile flex-v3 --engine 1 \
  --pin-mapping 2,5,0,7 --writable-mask 4 \
  --recipe experiments/recipe_preflight/example.json \
  --output build/routed-trigger-new
```

The compiler and auditor stay paired at that revision. Use absolute `--recipe`
or `--candidate` paths for inputs stored in another checkout; do not relax the
historical source hashes to run later helpers.

Recipe maps require four distinct physical pins and permission to drive logical
P2. Omitted route arguments select the reset-default mapping and writable mask
15; explicit routing is rejected for older profiles. The checker validates these
requirements before creating evidence or starting a simulator.

## Physical qualification remains separately bound

`submission-binding.json` checks exact promoted sources and selected metadata.
`physical-binding.json` checks the retained qualification for the routing circuit,
including extracted timing corners and official
prechecks; the qualification also identifies the earlier routed functional replay. These bindings do not rerun physical implementation. The full release
packager independently re-audits retained observations before exporting them.

Read `index.html` for the visual overview and both recipe pages for interactive
recorded traces. Accept a reviewer run only when the host receipt reports
`status=complete` / `exit_code=0` and all eight child reports pass. A Docker
startup failure or missing simulator output is invalid evidence, never a
behavioral rejection. Cached local runtime execution does not establish a fresh
dependency installation.

These are bounded digital checks. They establish neither exhaustive program
correctness nor board electrical behavior, SDF timing replay, manufactured
silicon performance, human productivity or superiority over alternative tools.
