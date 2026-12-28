# Physical checks for the byte-operation candidate

This experiment builds the isolated accumulator/CRC candidate at 40 MHz. It
does not replace the frozen circuit or change Buscraft's supported 20 MHz
release. The core comes from `experiments/hardware_extension/rtl/flex_core.v`;
the loader and top-level pin routing are unchanged.

The run starts with fresh synthesis in the original 6x4 tile area. A 25 ns
clock period replaces 50 ns. The I/O delay percentage changes from 20 to 40
so that the absolute input and output budgets stay at 10 ns. The 6 fF output
load, clock uncertainty, transition and derating stay unchanged. The default
profile keeps all other resolved settings unchanged too. The optional margin
profiles below declare their optimizer changes separately; preflight checks
the exact differences before running CAD.

## Run locally

The commands require the previously pinned local LibreLane image, CMOS5L PDK
and Tiny Tapeout support files. They use cached dependencies, never pull an
image, and run containers without network access. `--assets` names the local
directory holding those dependencies. Preparation fails if the expected
versions or hashes differ.

```sh
python3 experiments/hardware_physical/run.py \
  --assets /path/to/cached-assets \
  --output build/hardware-physical-fresh --launch

python3 experiments/hardware_physical/run.py \
  --output build/hardware-physical-fresh --collect
```

The collector returns immediately while the build runs. Once it exits, the
collector retains its status and complete log. Each build requires a fresh
directory; it does not restart a failed run. Keep the prepared source files
unchanged during execution because their hashes bind the results to the input.

After completion, independently audit the result:

```sh
python3 experiments/hardware_physical/audit.py \
  --physical-root build/hardware-physical-fresh \
  --output build/hardware-physical-audit-fresh
```

The audit checks all 28 required physical metrics across the fast, typical
and slow cell corners. It also checks the effective exported timing
constraints, raw timing coverage, source identity and the exported layout,
netlist and parasitic files. A successful flow alone is insufficient: the
flow's default timing acceptance selects only the typical corner.

Run the unchanged official layout checker against the completed exports:

```sh
python3 experiments/hardware_physical/precheck.py \
  --assets /path/to/cached-assets \
  --physical-run build/hardware-physical-fresh \
  --output build/hardware-layout-fresh
python3 experiments/hardware_physical/precheck.py \
  --output build/hardware-layout-fresh --execute
```

This uses a separately pinned local image and requires all nine official
cases to finish without failures or skips. Preparation verifies dependencies;
execution waits for a successfully completed physical run. It does not launch
a GitHub workflow.

The existing byte-operation fixture can replay the final unpowered netlist:

```sh
python3 experiments/hardware_extension/run.py \
  --iverilog /path/to/oss-cad-suite/bin/iverilog \
  --vvp /path/to/oss-cad-suite/bin/vvp \
  --clock-period-ns 25 \
  --netlist build/hardware-physical-fresh/runs/candidate/final/nl/tt_um_stephen_ebert_flex.nl.v \
  --cell-model /path/to/pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v \
  --cell-model /path/to/pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v \
  --output build/hardware-routed-replay-fresh
```

The 45 public-pin application cases use the routed netlist at the selected
25 ns period. The 7,428 core unit cases use RTL at their fixture's fixed 50 ns
period; `--clock-period-ns` selects only the application period. Compare the
response CSV and complete UART bit trace
against the earlier RTL run; a matching cycle trace is a functional check,
not a timing simulation.

The evidence collector requires all three results and verifies each archived
file after writing the packet:

```sh
python3 experiments/hardware_physical/package.py \
  --physical-root build/hardware-physical-fresh \
  --audit-root build/hardware-physical-audit-fresh \
  --precheck-root build/hardware-layout-fresh \
  --replay-root build/hardware-routed-replay-fresh \
  --output results/hardware-physical-fresh.json
```

It compares the routed observations against the retained 40 MHz RTL and
mapped runs from the byte-operation experiment. Those comparison directories
must be restored before packaging. The raw layout, netlist and timing results
remain available independently of the combined packet.

The measured run's archive is 108 MiB and remains local, outside Git. Its
result record and file inventory are committed with the experiment. A clone
does not contain the archived reports or cached dependencies. The current
archive retains the source and documentation snapshots present when it was
created; later documentation about local storage does not alter those bytes.

## Setup-margin follow-up

To reproduce the [margin-improvement experiment](../../docs/hardware-margin-40mhz.md),
prepare a new directory with an explicit optimizer profile:

```sh
python3 experiments/hardware_physical/run.py \
  --assets /path/to/cached-assets \
  --optimization-profile setup-margin-2ns \
  --output build/hardware-margin-fresh --launch
```

Collection, audit, layout precheck and routed replay use the same commands
above with that new directory. The profile changes only
`PL_RESIZER_SETUP_SLACK_MARGIN` and `GRT_RESIZER_SETUP_SLACK_MARGIN`, both to
2 ns. The effective timing constraints stay unchanged. The audit additionally
requires at least 0.5 ns final setup slack in every cell corner. A successful
flow exit is insufficient if that stronger target fails.

The retained first trial used `setup-margin-1ns` and missed the 0.5 ns target.
To include its failed audit when packaging the accepted second trial, add:

```sh
--rejected-audit-root build/hardware-margin-audit-01 \
--source-snapshot-manifest build/hardware-margin-audit-01/source-snapshots.json
```

These are options for `package.py`, in addition to its required directories
and fresh output name. The file list identifies the exact historical checker bytes
retained before the second trial. Missing or mismatched historical bytes are
an error, not a reason to omit the rejected trial. The output archive remains
local and ignored by Git unless separately reviewed and uploaded.

If a reporting process is interrupted while its checker container continues,
`recover_precheck.py` can collect the existing execution. It requires a captured
container exit, all nine raw XML results and unchanged tool and input hashes.
It writes a separate report and preserves the interrupted report and log.
Pass that report to `package.py --precheck-report /path/to/recovered/report.json`;
the packager rechecks the proof and includes it in the archive. This is recovery
of a completed execution, not permission to treat an incomplete run as passing.

## Scope

This is block-level analysis using nominal extracted interconnect resistance
and capacitance at three cell PVT corners. Magic checks the exported GDS for
design-rule violations. LVS uses routed DEF/LEF extraction with library
SPICE, rather than transistor extraction directly from the GDS. The separate
official layout precheck and routed functional replay have their own receipts.

Static timing results do not establish board timing, package behavior, power,
temperature or silicon operation. Functional replay does not include SDF
delays. The [controller and Linux follow-up](../../docs/clock-profile-40mhz-results.md)
qualifies selected digital paths at the new clock. It does not establish
physical board timing or promote every existing application recipe.
