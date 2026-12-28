# Prepare a fresh physical run from the integrated source

Use `tools/prepare_identity_physical.py` for the current identity/readback
hardware. The historical `hardware_physical/run.py` deliberately pins the
earlier core. The original identity screen/full launchers deliberately pin the
candidate's `9c9ca33` working-tree base. Those guards remain unchanged.

The new adapter checks `tools/check_buscraft_build.py`, verifies the complete
restored identity packet against the published file inventory, and copies the exact
current three RTL files into a fresh input directory. It retains the accepted
6×4 geometry, 25 ns clock, absolute 10 ns I/O budgets, 2 ns optimization margins,
80-step flow, runtime image, PDK and support-tool pins. It records the current
Git HEAD as provenance without requiring HEAD to remain the old candidate base.
New RTL or altered physical settings require new qualification; this adapter
will reject them.

Restore the packet first using [PACKAGE.md](PACKAGE.md). The local preflight
requires the already cached pinned Docker image and assets; this is not a
dependency installer. Point `--assets` at a checkout containing
`build/physical-closure-tools/pdk` and `build/tt-support-tools`. The default
Docker executable/socket suit the reviewed macOS host; both have CLI overrides.

```sh
python3 -B tools/prepare_identity_physical.py \
  --evidence build/identity-evidence-restored-new \
  --assets /absolute/path/to/cached-assets \
  --output build/identity-current-physical-new
```

This command resolves and checks configuration in the pinned offline container.
It executes **no CAD stage** and writes `physical_steps_executed: false`.
The preparation binds current source, accepted configuration, restored evidence,
runtime and commands. Existing output directories are never overwritten.

`next-commands.json` gives the exact commands for that preparation. A later
explicit execution of its generated launcher starts a fresh full flow:

```sh
python3 -B build/identity-current-physical-new/launch-prepared.py
python3 -B experiments/identity_physical/full.py collect \
  --output build/identity-current-physical-new
```

The launcher refuses changed checkout/input bytes or an existing run. Prepare
again into a new directory after any source, tracked documentation or untracked
file changes. Preserve all attempts. Collection is read-only while the container
is running; after exit it writes the original flow/container/input receipts.
Do not execute the launcher to inspect already retained evidence.

After a fresh flow exits successfully, the independent audit and separate
official precheck use the unchanged acceptance rules:

```sh
python3 -B experiments/identity_physical/full_audit.py \
  --physical build/identity-current-physical-new \
  --output build/identity-current-physical-new-audit
python3 -B experiments/identity_physical/precheck.py \
  --physical-run build/identity-current-physical-new \
  --assets /absolute/path/to/cached-assets \
  --output build/identity-current-physical-new-precheck
python3 -B experiments/identity_physical/precheck.py --execute \
  --output build/identity-current-physical-new-precheck
```

Flow exit alone is not acceptance. Require the complete 28-metric audit, raw
three-corner timing/coverage review, nine official prechecks and independently
source-bound functional final-netlist tests. Gate execution must use that new
run's exported netlist and models; an older passing artifact cannot stand in
for the new run. These remain separate tests without SDF or board measurements.

The integration work tested only preparation/configuration preflight at
`build/identity-integration-20261030-01/physical-preparation-01`. It did not launch
the emitted CAD command. The candidate's already completed qualification stays
unchanged in its portable evidence packet.
