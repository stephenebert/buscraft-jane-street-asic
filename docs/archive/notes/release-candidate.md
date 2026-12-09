# Local release candidate: September 28, 2026

> Historical record. Some paths below refer to files in the original engineering workspace. For the selected design, see the [reviewer guide](../../reviewer-start.md).

**October 2 scope update:** the September package below remains frozen.
The [pre-silicon supplement](presilicon-evidence-package.md) now packages newer
hosted and local ASIC evidence from a checked clean checkout. Physical prototyping and
parts purchases are optional; neither is a current submission-preparation gate.

This candidate freezes current source, evidence and the judge's brief together
for local review. Packaging does not publish the repository, submit an entry or run
GitHub jobs. Hosted work was deferred until October at the owner's request;
the October retries (`results/hosted_ci_retry_20261001.json`) have now passed
for the matching design inputs. Their separately saved artifacts are not
retroactively part of the September candidate ZIP.
The earlier release audit (`docs/release-audit.md`) retains its original source scope.

Read the [judge's brief](../../judges-brief.md), then use the
[90-second walkthrough](reviewer-walkthrough.md) to present the saved results.
The contribution is a time-aware peripheral application of established
compare/select/continue ideas. The [diagnostic pilot](../reviews/diagnostic-pilot-review.md)
showed a 16/16 ceiling tie in both conditions, not a productivity advantage.

## Contents and source identities

The [local packager](../../../tools/package_release_candidate.py) takes committed
`main` source and explicitly named, hash-verified artifacts. It creates:

- A complete Git bundle plus a readable committed-source mirror. Full history
  is required by the experiment declarations; uncommitted work is excluded.
- The complete reviewer run measured at `32d4ccb`, with wrapper provenance,
  authentic source/extract notices and native runtime attribution. Packaging
  adds no experiment run and changes no measured result.
- The `25e5c3e` reset qualification archive. Its isolated candidate is the
  implementation adopted at `32d4ccb`; five physical input hashes must still
  match current source. Current GDS, LEF, netlist, SDC and nominal SPEF are also
  available directly with attribution and current metadata/datasheet.
- The frozen `4ec3801` diagnostic-pilot archive with its negative result.
- A README and per-file manifest, followed by ZIP CRC/hash and local full-clone
  verification. The clone must contain the recorded declaration commits.

The reviewer run's physical summary is historical `83f1680`. It is retained
unaltered and is not evidence for the active reset implementation. The current
layout is backed by the separate qualification archive. The preserved 97 MiB
raw historical physical archive remains an optional companion outside this
minimum package. Downloaded toolchains, Docker images, vendor PDFs, unrelated
generated Linux excerpts and standalone bench firmware kits are not included.

## Reproduction and packaging

From the unpacked candidate, `git clone --branch main source.bundle review-src`
creates a full local checkout without GitHub. In that checkout run
`./demo/reviewer/run.sh`. Git, Bash and local Docker are required. Initial
dependency setup can download pinned public inputs; experiment execution is
offline. Linux ARM64 on this Apple-silicon laptop is the measured environment.

For physical evidence, create a separate bundle clone at `25e5c3e` and follow
the qualification ZIP's `QUALIFICATION-EVIDENCE.md`. Never overlay that archive
onto current source: it includes historical baseline files. Read the complete
qualification records before rebuilding; tools and PDK caches are separate.
The diagnostic replay preserves historical absolute paths and refuses an
existing score output; its review explains those limits.

To repackage locally, after committing the intended source and supplying the
three recorded evidence archives plus qualified final views:

```sh
python3 tools/package_release_candidate.py --output-dir build/release-candidate-new
```

The packager uses Python 3.9 or newer, Git and existing artifacts. It does not
run the demonstrations or physical flow. It refuses an existing output
directory, a changed packager, a non-main HEAD, mismatched evidence or changed
physical inputs. Failed output is retained for diagnosis. Its output report
records the candidate ZIP hash and the verified source revision.

## Remaining gates

Hosted test, mutation and physical workflows now pass at `2e23f11`. Bind the
final release revision to these tested inputs and include the new evidence
record in the final release inventory. Repeat affected checks if executable
inputs change. Public release and final entry submission remain separate decisions.
The [parts assessment](../reviews/parts-readiness-update.md) is retained for an optional
future FPGA build; no kit order is planned.
No board or silicon has been measured; digital qualification cannot establish
analog behavior or final shuttle compatibility. No selection probability is
claimed.
