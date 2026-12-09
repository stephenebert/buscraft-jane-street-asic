# Complete programmable implementation area comparison

This experiment compares unchanged complete chips under one mapping recipe.
It supplements the [robust-trigger experiment](../robust_trigger/README.md).
Read the [review](../../docs/archive/notes/area-advantage-review.md) for the result and the
feature tradeoffs. The plan was saved before mapping; its acceptance threshold
is a 20% reduction in summed Liberty cell area at both declared mapper targets.

## Required local inputs

Run commands from the repository root. This supplement uses the existing
qualified source and evidence, rather than downloading new versions:

- Current `src/project.v` and `src/programmable_output.v`, with their hashes
  bound to the qualification and native receipts.
- Pinned Tempo source and license in
  `build/robust-trigger-native-tempo-02/source/vendor`.
- `results/robust_trigger.json` and the qualification/native evidence it binds.
- Native tools in `build/tools/oss-cad-suite`, and the IHP CMOS5L PDK in
  `build/physical-closure-tools/pdk`.
- For mapped replay, the original qualification directories
  `build/robust-trigger-ours-03` and `build/robust-trigger-tempo-qual-03`, with
  the independent receipts in `build/robust-trigger-independent-03`.
- For mapped replay, a local Docker daemon and the already available pinned
  runtime image specified in `replay.py`. The container has network disabled;
  the runner accepts only a local Unix socket.

These commands are an evidence-supplement workflow with existing assets, not a
standalone clean-checkout installer. Exact executable versions and hashes,
source snapshots, library, LEF, licenses, scripts and commands are retained
in `build/area-advantage-02`. The mapped replay records its image configuration,
cell models, original bench, loaded programs, raw traces and compile command.

## Map and audit

Use fresh output names; commands refuse to replace evidence.

```sh
python3 experiments/area_advantage/run.py \
  --output build/area-advantage-reproduce-01

python3 experiments/area_advantage/audit.py \
  --run build/area-advantage-reproduce-01 \
  --output build/area-independent-reproduce-01/audit.json \
  --controls build/area-independent-reproduce-01/controls
```

The complete tops include their loaders, writable instruction memories and
public ports. Mapping does not load firmware or tie host inputs to constants.
Both default RTL memories become flip-flops. All mapped cell instances count.
The auditor is separate from the mapping runner and independently reads the
mapped JSON, Yosys statistics and library. It also checks source identities,
ports, memory capacities and geometry metadata.

Use the summed **Liberty-reported cell area** as the frozen metric. Two PDK
entries disagree with LEF dimensions; the audit records the discrepancy and
the review explains it. The original runner's `_um2` labels do not certify
geometrical area. ABC delay targets also do not establish timing closure.

## Replay the exact qualification on mapped cells

For example, replay our 50,000 ps mapping output:

```sh
python3 experiments/area_advantage/replay.py \
  --implementation ours \
  --abc-target-ps 50000 \
  --netlist build/area-advantage-reproduce-01/ours-d50000/mapped.v \
  --output build/area-replay-ours-reproduce-01
```

Run the corresponding command for `tempo`, and for each 20,000 ps mapping
output, with fresh output paths. `--docker-host unix:///absolute/path/docker.sock`
can select another local socket. The default is the user's Docker Desktop
socket.

The runner first re-audits the original 112-case reference. It compiles the
unchanged saved bench, the supplied mapped netlist and the two pinned IHP
functional cell-model files. No behavioral ASIC implementation is compiled.
The host loads the same two recipes through the normal public interface.
All 112 newly generated raw CSV files must match their implementation's
original RTL traces byte for byte. A mismatch, missing case, changed input
or failed process fails the check and retains its evidence.

This is a bounded zero-delay functional check. It is not formal equivalence,
SDF timing simulation, full native-driver replay on these new mapped netlists,
analog-pad validation or silicon testing. The two mapper targets yield identical
netlists per implementation, so repeating their fixtures adds no unique traffic
conditions.

## Saved result and independent replay recount

The [result receipt](../../results/area_advantage.json) binds all current
artifacts. The successful mapping is `build/area-advantage-02`; the final area
audit is `build/area-advantage-independent-02/audit.json`. Successful mapped
replays are:

| Implementation | 50,000 ps output | 20,000 ps output |
| --- | --- | --- |
| Ours | `build/area-replay-ours-d50000-02` | `build/area-replay-ours-d20000-01` |
| Tempo | `build/area-replay-tempo-d50000-02` | `build/area-replay-tempo-d20000-01` |

All four pass 112 raw-trace comparisons. A separate checker and its report are
preserved in `build/area-replay-independent-01`; eight changed artifacts are
rejected. Its standalone entry point creates its own negative-control copy,
so do not rerun it over the already populated evidence directory. To recount
the saved successful runs without changing them:

```sh
python3 - <<'PY'
import importlib.util
from pathlib import Path
p = Path('build/area-replay-independent-01/check.py').resolve()
spec = importlib.util.spec_from_file_location('independent_recount', p)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
for implementation, target, attempt in (
    ('ours', 50000, 2), ('tempo', 50000, 2),
    ('ours', 20000, 1), ('tempo', 20000, 1),
):
    folder = Path('build') / f'area-replay-{implementation}-d{target}-{attempt:02}'
    print(module.audit(folder.resolve()))
PY
```

Use `module.audit()` on another completed replay directory to check its
artifacts in the same way. Earlier failed launches, failed audit crosschecks
and the first mapping preflight remain preserved and are identified in the
receipt. None is relabeled as a simulation pass.
