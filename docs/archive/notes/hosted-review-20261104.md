# Official 40 MHz build and independent artifact review

[Official run 41982885928 in the private engineering repository](https://github.com/stephenebert/buscraft/actions/runs/41982885928)
completed successfully on November 5, 2026 (UTC), from exact source
`0f9fda917b2fe96e9977f97894991758e7e45c3a`. All three jobs completed on the
first attempt: GDS build, official precheck and functional gate tests. An
independent offline audit of the downloaded artifacts passed with no errors.
This report covers the 6×4 layout. See the [50 MHz layout checks](../../current-release.md#physical-implementation) for the submitted 8×4.

| Check | Observed result |
| --- | --- |
| Circuit and constraints | `tt_um_stephen_ebert_flex`, CMOS5L, 6×4 outline, 40 MHz / 25 ns; all 33 nonmetadata user settings checked against the resolved configuration. |
| Source binding | Archived `info.yaml`, configuration and all three production RTL files match the executed commit byte for byte. |
| Final metrics | All 28 required checks pass: four aggregate zero-error checks and eight checks at each of three cell corners. |
| Official precheck | All nine named cases pass, with no failures, errors, skips or retries; logs retain the CMOS5L rule execution, including all seven required contact/via enclosure rules. |
| Functional gates | All six expected current `flex-v3` cases pass, with no failures, errors, skips or retries; the measured simulation clock period is 25,000 ps. |
| Artifact transport | All five raw ZIP sizes and SHA-256 digests match the saved GitHub artifact metadata and the exact run/source identity. |
| Export consistency | Packaged GDS, netlist, LEF and nominal SPEF match the corresponding final build files byte for byte. |

The pinned official action remains
`3412659307918422f3f0727917cf9b499aaca588`. The repository workflow adds strict
source/settings and final-metric checks, plus an explicit post-action XML check
that requires the complete current six-test suite. The independent audit also
checks the actual XML cases and logs; a successful workflow status alone is
insufficient. The tools revision is
`f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e`, the PDK revision is
`2bbec755dc67ca3db0261c3d6163e15735d66710`, and LibreLane reports `3.1.0.dev3`.

| Recorded cell corner, nominal RC | Setup slack (ns) | Hold slack (ns) |
| --- | ---: | ---: |
| Fast | +3.414360 | +0.129622 |
| Typical | +2.679346 | +0.319784 |
| Slow | +1.467084 | +0.672098 |

Every corner reports zero setup, hold, slew, capacitance and fanout violations.
The final GDS SHA-256 is
`64fcda2795a48400ce85a6a7c064e2915dab1ebe730522ec034929acaad95e41`;
the final netlist SHA-256 is
`656710879ddec533854adedc08bdba80c3f0ff79e4cbef399f67e1408dad4de2`.
The exported SDC contains the checked 25 ns clock constraint.

Raw timing reports contain 138 unannotated drivers per corner before the
upstream exclusions, zero partially annotated drivers and zero remaining
filtered unannotated drivers. Those counts agree with the raw and final
metrics. Verbose setup-coverage checks report no concerns, and unpropagated
clock reports are empty. The audit retains the raw reports and cross-checks
the filtering; it does not independently reclassify every excluded net or
establish exhaustive path or pad coverage.

The flow logs retain warnings, including a width-expansion lint warning,
intermediate routing estimates, generic SDC fallback and unsupported enclosure
syntax in the router. The final timing/connectivity checks and separate
official precheck passed. The build flow skips its own KLayout DRC stage;
the separate official precheck executes its recorded CMOS5L checks. No claim
is made that every optional flow check ran or that the logs are warning-free.

Gate simulations are functional and have no SDF delays. Their official
artifact contains the XML result and waveform but omits the copied input
netlist. That input is bound through the pinned action's copy command and
logged compile path to the hash-checked exported netlist, rather than a
separately archived gate-input file. Static timing covers the three recorded
cell corners with nominal extracted RC. No board, package or silicon
measurements are added.

The saved independent result is `independent-audit-01.json`, with a byte-identical
[tracked copy](../../receipts/hosted-review-20261104.json), SHA-256
`e49038152fe3f41d8bd14197c7a98dfc003a70f487b39e71a077026f4c872446`.
Its auditor SHA-256 is
`b4b3a204265582a60c50edce77196371f1a30de8f2e5e13304193fc21b4a4051`.
The November hosted supplement uses `hosted-review-20261104-evidence.tar.gz` and
`hosted-review-20261104-receipt.json` to retain the raw ZIPs, terminal metadata,
logs, annotations, source snapshots and audit identities beyond workflow
artifact retention.

An early inspection exposed an auditor schema assumption: five deprecated
configuration names appear under canonical names in LibreLane's resolved
configuration. The failed direct-key lookup, original auditor and packager,
explicit five-name correction and positive/negative tests are preserved.
Every canonical value remains required and equal to the input; a legacy key,
when present, must agree too. No setting was dropped or acceptance relaxed.
All 61 focused auditor/packager controls pass normally and under optimized
Python. This schema correction did not rerun or alter the hosted build.

The terminal collection records Actions disabled again, both repositories
private and no spending-budget change. This report adds to the
[November software review](review-fixes-20261104.md); it does not replace the
earlier physical qualification or frozen 20 MHz evidence.
