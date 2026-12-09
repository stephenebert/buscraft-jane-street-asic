# Pre-silicon evidence handoff: October 2, 2026

The original validation produced a 7.6 MiB supplement at `build/presilicon-supplement-clean-02/package/protocol-emulator-presilicon-supplement-f3789549f08c.zip`.
The archive and its extracted README stayed in the engineering workspace.
The [completion record](../../../results/presilicon_supplement_package.json) binds the
archive, source, packaging and independent verification reports.

This supplements the older release and reviewer packages. It does not replace
or redate their experiments. No simulation or physical-design flow was rerun
during packaging, and no board, network service or fabrication was used.

## Contents

The archive contains 814 members, including the complete 696-file committed
source mirror at `f3789549f08cf0c1f40050235eb0c6dfd047fca9`. Uncommitted I2C
work is excluded. Subsequent package-completion documentation is outside that
source snapshot; the production and experiment inputs are unchanged.

The selected evidence includes:

- The 17-case, 469-check MCP23017 replay on the exact routed ASIC netlist,
  its traces, independent audit and input-guard results.
- The five mapped synchronizer-chain reviews, thirty explicit timing paths,
  raw STA reports and checker-test results.
- The SDF capability probe, unsupported timing-check result and retained
  unsuccessful preparation reports.
- The October hosted physical audit and matching GDS, LEF, DEF, netlist,
  SDC, metrics and nominal SPEF, with project and IHP attribution.

The [validation summary](../../presilicon-validation.md) explains the engineering
results and their limits. Ordinary effect-aware callbacks matched the selected
MCP23017 continuations; packaging supplies no new superiority or novelty claim.

Downloaded tools, dependency caches, generated Linux excerpts and binaries,
PDK models/libraries, large waveforms and the full physical-flow ZIP are
excluded. Their verified identities and the explicit exclusions remain in
`PROVENANCE.json`. The included source mirror has no Git history and is not a
self-contained rerun kit. Use a full repository checkout and the experiment
READMEs with their pinned dependencies to reproduce numerical results.

## Handoff checks

The packager ran from a fresh full local clone with its remote removed. It
verified 328 existing references and created a deterministic archive. An
independent check verified every archive digest, byte count, file mode and CRC,
compared all source files with Git, extracted and rehashed the payload, and
checked all eight internal README links. A second packaging run produced the
same ZIP bytes.

Nine focused guard tests pass. An actual invocation with changed production
source was rejected before creating output. Reusing the completed output was
refused with the existing files unchanged. All 70 protected source/evidence
files and 102 prior result records remain unchanged. The first successful
package at `9afcf01` is retained; `f378954` corrects attribution wording about
the already credited PDK-derived diagnostic rule in the source mirror.

From a committed full checkout, with the original saved caches available:

```sh
python3 tools/package_presilicon_supplement.py \
  --evidence-root /path/to/repository-with-saved-build-evidence \
  --output-dir /path/to/fresh-output
```

The source and evidence identities must match the recorded receipts. The tool
refuses existing output, changed selected source, missing or corrupt evidence,
escaping paths and symlinks. It does not fetch dependencies or rerun experiments.

## Remaining steps

Keep the production design frozen unless new requirements or a defect justify
a change. Public release and the final entry remain separate actions; nothing
was pushed, published or submitted. Confirm the final shuttle interface and
acceptance requirements before fabrication. Actual silicon measurements follow
fabrication. Purchasing or assembling a prototype is not part of this plan.
