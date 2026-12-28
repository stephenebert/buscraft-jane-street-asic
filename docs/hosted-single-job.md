# October 2026 hosted checks

The `hosted single-job verification` workflow ran the pinned Tiny Tapeout
build, precheck and gate tests in one Ubuntu job. Files stayed in the runner
workspace between stages. The workflow saved the evidence in a draft release
in the original engineering repository.
For the 50 MHz chip, see the [current layout checks](current-release.md#physical-implementation).

## Verified run

[Run 38198023828](../results/hosted_flex_v3.json)
completed successfully on October 12, 2026, using source
`5e537ad857f2fd96554e14f0e3de3108ee21ecc8`. It took 4 h 22 min:
about 1 h 56 min for the physical build, 2 h 19 min for precheck and one
minute for functional gate tests, plus setup and evidence transfer.

The [independent result](../results/hosted_flex_v3.json) verifies all **28 physical
checks, nine official prechecks and five functional gate cases**, with no
failures, errors or skips. It checks the 948 listed files and reconstructs
the captured 1,868-file source archive to the exact Git tree. Packaged GDS,
netlist, LEF and nominal SPEF match the final physical outputs. Worst setup
and hold margins are **+26.681607 ns** and **+0.143417 ns**, matching the retained
local qualification at 50 ns. The frozen engineering ZIP is unchanged.

The [timing review](../results/hosted_flex_v3/timing-review.md) inspects all three
corners. Each has 128 raw unannotated clock-load outputs, verified disconnected
in the final netlist; partial and filtered counts are zero. All non-clock
top-level I/O has generic timing constraints. Clock-header label errors in the
upstream reporting script and raw tool diagnostics remain documented. The
reports do not establish pad/package timing, final-GDS transistor extraction,
power integrity or silicon operation.

**Capture limit:** the gate-input copy itself was not included in the archive.
The archived `tt_submission/tt_um_stephen_ebert_flex.v` has the saved gate-input
checksum and the earlier local routed-netlist checksum. Copying it to
`test/gate_level_netlist.v` reconstructs that input content. Evidence that the
hosted tests used those bytes remains the in-run checksum and the terminal
copy/compile log with five passing cases. The offline audit checks that evidence
and the packaged netlist; it does not restore the historical runner copy or
rerun the tests. See the [input identities](../results/hosted_flex_v3/download-audit.json)
and [local comparison](../results/hosted_local_comparison.json). A VCD is retained;
the optional FST and `test/output` directory were absent. No SDF delays were used.

The earlier run `38188791193` used the unmodified official workflow. It hit
the Actions storage quota during artifact upload, so GitHub skipped the
remaining checks. Both repositories were private at the time. After the
October 12 run, Actions was disabled again in the original Buscraft
repository. The spending limit stayed at $0.

### Hosted versus locally qualified outputs

The [post-run comparison](../results/hosted_local_comparison.json) checks the
hosted outputs against the files recorded in the frozen Buscraft qualification.
It verifies each local file against that record and each hosted file against
the file list from the hosted run before comparing their contents.

| Output | Comparison |
|---|---|
| Routed netlist and LEF | Byte-identical. |
| DEF, powered netlist, SDC and SPICE | Byte-identical. |
| GDS layout | All 2,893,882 records compared; only 49 library/structure date records differ. Every other byte is identical. |
| Nominal SPEF | Only the `*DATE` line differs; all other line bytes are identical. |

The record retains both hashes for differing files and all changed date
payloads. GDS date fields were masked only in memory for a separate comparison
digest; neither original file was altered. No geometric XOR was run.

This connects our earlier routed experiments to the **same netlist bytes**
produced by the hosted build. It does not rerun those experiments or establish
fresh execution in separate jobs. This is a descriptive comparison performed
after the run, not a preregistered acceptance criterion. The frozen baseline and
existing release archives are unchanged; this note and its result are an
additive repository update.

### Inspect or restore

The engineering release `hosted-flex-v3-38198023828-1`
contains the original runner assets and `hosted-review-supplement.zip`.
The small supplement adds terminal receipts/logs, independent reviews, current
documentation and a matching write-up PDF. The checksums cover these files and
the external runner archive. Source execution and documentation revisions are
identified separately.

The saved packets describe the release at capture. Access to those files
requires the original engineering repository.

From a full checkout of `stephenebert/buscraft`, with Python 3.10+ and authenticated
GitHub CLI, use a new destination:

```sh
mkdir -p build/hosted-review/downloads
gh release download hosted-flex-v3-38198023828-1 \
  --repo stephenebert/buscraft \
  --dir build/hosted-review/downloads
python3 -m zipfile -e build/hosted-review/downloads/hosted-review-supplement.zip \
  build/hosted-review/review
python3 -B tools/audit_hosted_download.py \
  --downloads build/hosted-review/downloads \
  --run-records build/hosted-review/review/receipts \
  --extracted build/hosted-review/extracted --extract \
  --output build/hosted-review/audit.json
```

The final command uses only the Python standard library, accepts an empty
extraction destination and rechecks saved evidence. It does not launch a build,
simulator or workflow. The supplementary `README.md` explains the file list and
standalone restoration command. Keep all supplied notices with both archives.

This changes evidence transport and job orchestration. It does not change
Buscraft, its 50 ns clock constraint, its 6×4 layout, the ordinary `gds.yaml`
workflow or the frozen engineering release. Describe a successful run as
**GitHub-hosted verification using pinned official tools with alternate
evidence transport**. It does not change the outcome of an earlier run.

## Run

To repeat the October run, keep the Actions budget at $0 with stop-usage
enabled. Use the standard `ubuntu-24.04` runner and check that enough
included minutes remain. The workflow has a six-hour limit and no automatic
retry or push trigger.

First dispatch with `transport_only=true` (the default). It verifies source
binding, creates a run-specific draft release, uploads a small receipt,
downloads it and compares its bytes. Only after that succeeds, dispatch the
same commit with `transport_only=false`.

The workflow needs `contents: write` for draft-release attachments. Checkout
credentials are not persisted, and no personal token is required. The
repository's visibility, default token permissions and spending limits are
not changed by the workflow.

## What must pass

- Exact promoted source and physical-settings binding.
- Physical implementation and all 28 final metric checks.
- All nine official precheck cases, with no failure, error or skip.
- All five Buscraft gate cases, with no failure, error or skip.
- Package identities for layout, netlist and parasitic data, plus raw timing
  report retention for independent inspection.
- Evidence packaging and upload. Missing stages cannot produce a green run.

`prepare_hosted_actions.py` verifies the pinned upstream commit and input
file hashes, then generates local copies of its three composite actions.
The build record and diff show how I removed the artifact transfers and the
duplicate tools checkout and gave each stage its own Python environment. Retained
upstream commands are kept intact. The original action files are unchanged.

The release attachment contains source, generated actions, configurations,
raw physical outputs and reports, precheck reports, gate results/waveforms,
stage outcomes and hashes. A failed run can also have evidence attached;
the existence of a draft release is not a pass. Download the bundle, verify
`SHA256SUMS`, inspect the audit and raw timing coverage, and compare the
receipt's commit/run identity with GitHub before using it as evidence.

After a manually enabled run, restore the repository's previous Actions
setting. Keep the original failed run and its logs. Do not delete previous
releases to make room or overwrite the frozen engineering package.

Gate tests are functional without SDF delays. These checks do not establish
board or silicon operation.
