# Reviewer preparation check

The current entry commands select the Buscraft hardware profile explicitly. The
[short inspection guide](../../reviewer-start.md) opens the frozen visual report
without Docker and points to the later Linux recovery evidence. The new
[portable recipe runner](../../../demo/recipe-portable/README.md) also makes it
possible to check a recipe without building the full reviewer runtime.

This work changes the handoff and adds a dependency option. It does not change
the Buscraft circuit, firmware compiler, test histories or independent auditor.
The engineering baseline remains `39baefd6d366`.

## What ran

Portable execution used clean committed source
`ccbc61caf10916f85b272955309318857bd4a727`. Both small runtimes were rebuilt with
`--fresh-runtime`, using a pinned Debian snapshot, Python and Icarus. Base-image
blobs could remain cached; package-install and image-build layers were rebuilt.
Qualification then ran without network access, against a read-only Git archive.

| Runtime on this Apple-silicon laptop | Repaired 64-word program | Original 61-word defect |
| --- | --- | --- |
| Existing verified ARM64 runtime, reused | 120/120; qualified | 24/120 fail; rejected |
| Fresh small ARM64 runtime | 120/120; qualified | 24/120 fail; rejected |
| Fresh small AMD64 runtime, under emulation | 120/120; qualified | 24/120 fail; rejected |

All used engine 0, map `[6, 1, 4, 3]` and writable mask `4`. Each comparison
matched all **240 raw public-pin traces**, covering both programs, against the
existing runtime. Firmware bytes and source inventories also matched. Rejected
programs received no `qualified.hex`.

An initial attempt with the original launcher failed during Docker builder
startup, before simulation. That failure is retained. The two reference runs
then used its documented `--runtime-image` option. The small launcher selects
the local builder explicitly; its recorded fresh builds succeeded. These
results do not claim a new fresh build of the original full runtime.

Eleven focused launcher tests cover architecture/input mismatches, preservation
of failed output, and cancellation cleanup. An independent code review found
that killing the Docker client could leave its container running; the new
launcher now removes its own named container in `finally` and retains an
invalid receipt for interruptions or cleanup failures.

## Reuse from a fresh checkout

An independent AI agent started from a fresh local clone at the same commit,
using the written instructions and the already-built ARM64 runtime. It was
given a new task: address `0x37`, pointer `0x2c`, first returned byte, falling
clock edge 7, engine 1, map `[7, 2, 5, 0]`, writable mask `4`. It also received
an existing HEX file to assess against those requirements.

The newly compiled 57-word recipe passed **120/120**. The supplied older
firmware failed **78/120** and was rejected. The agent traced that file to the
documented example's different address, pointer and event position. It ran each
qualification once without additional hints. Its ancillary source search did
guess a nonexistent filename; that failed command is retained.

The exercise also found a documentation error: the portable guide said the
compiler emits 64 words, but this recipe needed 57. The guide now says the
example uses 64 and the compiler uses **at most 64**. The original trial and
its instructions remain in the archive. The archived onboarding report records
commands, dependency reuse, discovery steps and other minor ambiguities.

This is a same-host, AI-assisted onboarding check. It does not establish human
preference, debugging speed, native x86 Linux host support or a second physical
machine. Native-host and human reuse remain useful external checks.

## Inspect the retained records

[Results and archive identity](../../../results/reviewer_preparation.json) bind the
runtime receipts, build logs, raw traces, failed attempt and onboarding record.
The [restoration receipt](../../../results/reviewer_preparation_verification.json)
records identical re-audit reports for all eight retained qualification runs.
The archive is an additional supplement; the baseline ZIP is unchanged.
`OMISSIONS.json` identifies two broad local Docker inventory logs kept outside
the packet; relevant runtime identities remain in the execution receipts.
No qualification measurements are omitted.
The review integrity check still verifies its 45 indexed artifacts and
317 retained source files. The short recovery restoration command re-audited
both retained cases and all 22 corrupted-evidence controls; it did not boot
Linux again. The frozen report's three linked HTML files had all 29 local
file links present.

To inspect this supplement, compare the archive's SHA-256 with `evidence.sha256`
in the linked result record, then extract into a new directory:

```sh
python3 - <<'PY'
import hashlib, json
from pathlib import Path
record = json.loads(Path('results/reviewer_preparation.json').read_text())
archive = Path(record['evidence']['path'])
assert archive.stat().st_size == record['evidence']['bytes']
assert hashlib.sha256(archive.read_bytes()).hexdigest() == record['evidence']['sha256']
print('Archive identity matches')
PY
mkdir build/reviewer-preparation-inspect
python3 -m tarfile -e results/reviewer_preparation_evidence.tar.gz \
  build/reviewer-preparation-inspect
```

For example, repeat the independent audit of the retained AMD64 rejection:

```sh
python3 -B -m experiments.recipe_preflight.audit \
  build/reviewer-preparation-inspect/portable-amd-bad/execution/qualification \
  --expected-recipe build/reviewer-preparation-inspect/portable-amd-bad/inputs/recipe.json \
  --hardware-profile flex-v3 --engine 0 \
  --pin-mapping 6,1,4,3 --writable-mask 4 \
  --output build/reviewer-preparation-inspect/repeated-amd-bad-audit.json
```

Expected: exit 1, rejected, 96 passed and 24 failed. That command decodes
retained observations; it does not rerun RTL. Use the portable runner's guide
for new execution. All these results concern the declared ideal digital
histories, without SDF, board or silicon measurements.
