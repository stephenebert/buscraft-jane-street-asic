# Historical two-engine register trigger

For the configurable-routing release, use `--hardware-profile flex-v3 --engine 0`
(or 1). Add `--pin-mapping 6,1,4,3 --writable-mask 4` to route logical
SDA/SCL/event/IRQ to those physical UIO pins, with only event P2 writable.
Maps must contain four distinct physical pins and permit P2 output. Omitting
routing selects reset-default routes and writable mask 15. The routing circuit
is compiled from the promoted `src` files; raw physical pins are independently
checked against the requested map. Profile, engine, mapping and mask are bound
into the execution, audit and reviewer page.

`flex-v2` retains the prior fixed-bank checker, and omitted profile retains
`legacy-v1`. Explicit maps are rejected for both older profiles. The external
HEX limit is 128 words for both two-engine profiles; the unchanged recipe
compiler emits at most 64. See the [routing reviewer](../../docs/archive/reviews/routing-reviewer.md)
for both complete eight-candidate matrices and their controls.

Change a supported I2C register trigger and get firmware with a reproducible
check of its actual pin behavior. You do not need to edit the simulation
testbench. The checker retains failed candidates and explains which bus
histories failed; it issues `qualified.hex` only after all 120 checks pass.

For the submitted chip, start with the [50 MHz examples](../../examples/README.md).

## Run it

These commands require the private engineering repository `stephenebert/buscraft`.
Run them from its root to select the original two-engine source.

```sh
git worktree add --detach ../protocol-emulator-qualified-recipe \
  21fdc313170cb52f362061684a56409275f143d5
cd ../protocol-emulator-qualified-recipe
```

Later assembler safeguards change a helper's source hash. This experiment
intentionally pins its compiler and auditor together; its historical source
checks are not relaxed. The commands below run in this qualified checkout.
Absolute `--recipe` and `--candidate` paths may point to new inputs elsewhere.

Requirements: Python 3.10+ and a local Docker daemon. The pinned runtime supports
Linux ARM64; other hosts may emulate that architecture, but have not been
qualified here. The first build needs internet access to download pinned
dependencies. Each simulation runs without network access, with a read-only
source snapshot. No SSH or remote daemon is used.

For a smaller, separately pinned runtime with an explicit ARM64 or AMD64
selection, use the [portable recipe path](../../demo/recipe-portable/README.md).
It runs this same qualifier; it does not reproduce the full Linux experiment
or the physical-design flow.

From the repository root, run the supplied recipe on engine 0:

```sh
python3 tools/qualify_trigger.py \
  --hardware-profile flex-v3 --engine 0 \
  --pin-mapping 6,1,4,3 --writable-mask 4 \
  --recipe experiments/recipe_preflight/example.json \
  --output build/my-trigger-check
```

This maps SDA/SCL/event/IRQ to UIO6/1/4/3. Only the event on UIO4 may drive;
mask `4` names logical P2, not physical UIO4. The simulation configures the
routes and releases any conflicting peer reservation. This command does not
program a physical board. Changing only `--engine 0` to `--engine 1` checks
that engine using the same declared map.

The output directory must be new. The command builds the pinned runtime if
needed. Use `--fresh-runtime` to rebuild dependencies without Docker's build
cache, or `--runtime-image IMAGE_ID` to reuse an available Linux ARM64 runtime
with the same dependency list. These options are mutually exclusive. A cached
run is recorded as cached; it is not described as a fresh dependency build.

Expect exit `0` and `QUALIFIED`, with all 120 histories passing. Inspect
`build/my-trigger-check/completion.json`: it must name `flex-v3`, engine `0`,
pin mapping `[6, 1, 4, 3]`, writable mask `4` and status `qualified`.
The detailed report is `build/my-trigger-check/run/result/report.json`;
the accepted image is `build/my-trigger-check/run/result/qualified.hex`.

The compiler still emits at most 64 words. The remaining capacity is available
for externally supplied programs; a pass covers this checker’s declared bus
histories, not every use of the spare words.

The example emits a rising P2 event after the third data-bit falling SCL edge
in the second returned byte of a read from seven-bit address `0x20`, register
pointer `0x0e`. The register-pointer write must be followed by repeated START
and a read of the same address. P0/P1 observe SDA/SCL without driving them.
Core clock is 20 MHz.

The JSON has exactly four integer fields:

| Field | Meaning | Accepted range |
| --- | --- | --- |
| `address` | Seven-bit device address, excluding the R/W bit | 8–119 |
| `pointer` | Complete one-byte register pointer | 0–255 |
| `data_byte` | Zero-based index of the returned data byte | 0 or 1 |
| `fall_in_byte` | One-based data-bit falling edge; excludes ACK/NACK | 1–8 |

JSON uses decimal integers. For example, wire address bytes `0xee` (write) and
`0xef` (read) both refer to seven-bit address `0x77`, represented as `119`.
Unknown fields, strings, booleans and out-of-range values are refused.

## Check an existing program

Add `--candidate PATH.hex` to check a program against the requested recipe.
This is useful when a register mapping changes or an old firmware file may
have been selected. The file must contain 1–64 lines of four hexadecimal
digits for `legacy-v1`, or 1–128 lines for `flex-v2` and `flex-v3`, one 16-bit
instruction per line. The tool simulates those instructions;
it does not replace them with newly compiled firmware.

- Exit `0`: all declared checks passed; use `run/result/qualified.hex`.
- Exit `1`: complete simulation, with a behavioral rejection. Inspect
  `run/result/report.json` and its referenced raw traces. No qualified file is
  issued. `candidate.hex` remains available for diagnosis.
- Exit `2`: invalid input, incomplete execution or invalid evidence. Inspect
  `host-invalid.json`, `console.log` or `run/result/invalid.json` where present.

The output contains source and recipe snapshots, exact program bytes, runtime
identity, build/simulation commands, 120 raw public-port CSV traces, decoded
timing checks and a verdict. SHA-256 bindings detect accidental mismatches;
they are not third-party attestation.

## See a real rejection

Generate the preserved original trigger, which can fire during unrelated traffic
after a short read. This is an intentionally defective example, not firmware
to load onto a board. Use a new input directory:

```sh
mkdir build/trigger-inputs
python3 - <<'PY'
import json
from pathlib import Path
from experiments.recipe_preflight.runner import normalize_recipe
from experiments.robust_trigger.program import firmware

recipe = json.loads(Path('experiments/recipe_preflight/example.json').read_text())
words = firmware(normalize_recipe(recipe)).words
Path('build/trigger-inputs/original-short-read.hex').write_text(
    ''.join(f'{word:04x}\n' for word in words))
PY
python3 tools/qualify_trigger.py \
  --hardware-profile flex-v3 --engine 0 \
  --pin-mapping 6,1,4,3 --writable-mask 4 \
  --recipe experiments/recipe_preflight/example.json \
  --candidate build/trigger-inputs/original-short-read.hex \
  --output build/my-trigger-rejection
```

Expect exit `1`, `REJECTED` and **24 of 120 histories failing**. No
`qualified.hex` should exist in that result directory. The console names the
first failed history and its raw-pin CSV; `run/result/report.json` retains all
outcomes. Exit `2` means invalid input or an incomplete run and is not the
expected behavioral rejection. Keep failed outputs; use a new directory to retry.

## What a pass covers

The fixed 120-history family includes seven recognition prefixes, positive
and negative target presence, short reads terminated by controller NACK,
STOP and repeated-START continuation, two bus rates (100 kHz and approximately
384.6 kHz) and three clock phases. An independent observer reconstructs
transactions from raw public ports and checks the selected edge window.
It does not use a stimulus-supplied timestamp as its expected event time.

This is bounded digital qualification. It does not establish behavior for
every legal bus history, arbitrary mid-byte aborts, analog signals or silicon.
The existing program is one-shot and has a 52.416 ms watchdog measured from
initialization. A first-byte trigger is correctly allowed during a one-byte
read. A second-byte trigger must not complete after the first byte is NACKed.

## Ordinary scripted workflow

The same compiler, simulator, stimulus and independent auditor are available
to scripts. Inside the supplied runtime, with this source on `sys.path`:

```python
from experiments.recipe_preflight.runner import qualify

report = qualify(
    {"address": 32, "pointer": 14, "data_byte": 1, "fall_in_byte": 3},
    "/results/my-check",  # must not already exist
    hardware_profile="flex-v3", engine=0,
    pin_mapping=(6, 1, 4, 3), writable_mask=4,
)
assert report["status"] == "qualified"
```

`qualify(..., candidate="/inputs/old.hex")` checks an existing candidate. A
capable alternative workflow may wrap this API and reuse its own recipes.
The new command packages these steps conveniently; fewer keystrokes alone
would not establish better debugging or superiority over another project.

The frozen plan and separate adaptation study record whether a useful
correctness advantage is actually observed. A tie or failure will be retained.
