# Jane Street competition readiness

> Historical record. Some paths below refer to files in the original engineering workspace. For the selected design, see the [reviewer guide](../../reviewer-start.md).

**Current scope, October 2:** Stephen is pursuing
[validation without buying hardware](../../presilicon-validation.md). Retained
FPGA/Pico parts and first-session plans are optional, not submission blockers.
Actual silicon validation remains a post-fabrication milestone.

Reviewed September 28, 2026 against the current
[official brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
and its linked CMOS5L template. The project meets the stated technical design
scope within its documented limits. **The submission is not yet complete:**
public release and final submission are outstanding, and final silicon
integration remains conditional on the actual shuttle interface.

This is a requirements/evidence audit, not a new protocol test, physical-flow
run, legal clearance or prediction of selection. The
machine-readable record (`results/competition_readiness.json`) identifies
source hashes, checked artifacts, release assets and remaining work.

**Subsequent reset update:** the organizers accept documented controller-managed
startup and recommend default-SDK reset compatibility when practical. The
reset-compatible top now captures a stopped-clock pulse and requires two
release edges before host traffic. Its [fresh qualification](reset-qualification-review.md)
and production integration (`docs/reset-integration-review.md`) supersede the earlier
reset limitation. Exact final shuttle details remain pending. The original
machine-readable audit and older physical results keep their original source
identities; they are not relabeled as measurements of the revised top.

## Requirement coverage

| Item from the brief | Current status | Supporting evidence and limits |
| --- | --- | --- |
| General-purpose, programmable protocol engine | Supported | A writable 64×16 instruction store, pin reads/writes, independent directions, branches, waits and counters implement framing in firmware. Four protocol pins and finite memory constrain workloads. [ISA](programmable-io.md), [RTL](../../../src/programmable_output.v). |
| New firmware after fabrication | Supported in digital tests | Public request/ACK loading changes programs without changing RTL; reset/reload experiments execute two distinct programs. This does not claim arbitrary protocol coverage. [Loader](../../../src/project.v), [reload evidence](../../../test/prehardware_reset/README.md). |
| UART, SPI and I2C starting coverage | Supported for declared workloads | UART transmit/receive, mode-0 SPI master/target, bounded I2C reads/writes and a repeated-START EEPROM target frontend. The documented examples are not complete implementations of every standard variant. [Generators](../../../tools/protocol_program.py), current official 15-group gate result (`results/hosted_ci_retry_20261001.json`). |
| IHP 130 nm CMOS5L and linked template | Matched | CMOS5L template revision `b86a2a7`; official action selects `ihp-sg13cmos5l`. Do not substitute the template's SG13G2 main branch. [Flow](../../../.github/workflows/gds.yaml). |
| Current maximum 6×4 tiles | Matched | `info.yaml` declares 6×4, matching the passing GDS package. The possible 8×4 expansion is not treated as available. [Metadata](../../../info.yaml). |
| Open-source submission | **Pending public release** | Project source has Apache-2.0 and attribution, but GitHub still reports this repository as private. Reviewer-only access does not satisfy this requirement. [Release scope](../../third-party-materials.md). |
| Deadline and final entry | **Not submitted** | The stated deadline remains January 18, 2027. The final form is still unposted. Signup is an optional updates channel; no signup or submission is claimed. |
| Distinctive functionality/design/verification | Judging assessment | The source-grounded EEPROM case makes a differing reply and stale choice inspectable; the MCP23017 case also compares interrupt effects when the first reply byte agrees. Host software supplies model comparison/selection; the ASIC supplies programmable timing, hold and continuation. Prior art and capable-comparator ties are retained. Novelty is not a pass/fail test or a guarantee of a prize. [MCP23017 case](../reviews/destructive-read-breakpoint-review.md). |

Physical FPGA testing is suggested when available. USB/Ethernet are stretch
goals; other named protocols, teams and language/verification examples do not
create additional mandatory features. We need not buy hardware, use Hardcaml,
implement Ethernet or prove universal originality to claim the existing
technical scope.

## Hardware evidence and remaining integration work

The reset-compatible implementation has a fresh local CMOS5L flow, mapped
functional tests and unmodified official prechecks. Its exact source and final
layout identities are in the [qualification record](reset-qualification-review.md).
The reset change leaves the instruction core, physical configuration, metadata,
checker and GDS workflow unchanged. The previous official hosted pass and its
438 timing witnesses remain historical evidence for the earlier top; they do
not automatically transfer to the new netlist.

The reset-specific review checks the actual mapped stages, routed distribution
and three-corner timing. Its recovery/removal results use the recorded SDC's
clock-related input delay. They are not a phase-unrestricted metastability
proof or measured pad behavior. Functional gate simulations have no SDF.

Follow the [startup contract](asic-reset-interface.md) and current
[datasheet](../../info.md). The revised top remembers reset while the clock is stopped,
but still needs two resumed edges to initialize the core. Host pin ownership,
REQ=0, checked loading and explicit START remain required. Actual final shuttle
clock/reset/enable behavior and electrical limits still require verification.
The historical submission ZIP remains unchanged; the final submission must use
the revised source, current datasheet and matching physical evidence.

The optional ULX3S/Pico bench has built firmware and a routed FPGA image, with
its own reset qualification. That wrapper exercises the EEPROM's two protocol
pins, not every generic ASIC I/O configuration. Board revision/header and
isolation-connector confirmation remain purchase gates. Voltage, continuity,
clock, USB and wire-level behavior remain bench measurements. Follow the
[bench checklist](eeprom-bench-checklist.md); none of these unmeasured items is
represented as a physical pass.

## Software reproduction and current CI

The reviewer command runs MCP23017, EEPROM, SPI and UART with pinned dependencies and
offline experiment execution. The earlier [reviewer record](reviewer-eeprom-review.md)
is historical. The reset integration record (`docs/reset-integration-review.md`)
identifies the new committed-source replay and its exact results. The startup
helper's algorithm is unchanged; its synthetic API tests remain separate from
actual RTL, GPIO or board measurements.

The inspected test, GDS and RTL-mutation jobs at `c7e240f` were **not started**;
all had zero executed steps, and the dependent GDS precheck/gate jobs were
skipped. The hosted-CI record (`results/reset_integration_ci.json`) preserves
the exact run identities and annotations.
GitHub attributes this to an account payment or spending-limit restriction;
the available annotation does not identify which condition applies or promise
that a quota reset will resolve it. No settings were changed. These job failures
are infrastructure status, not failing simulations or new physical results.
The historical passing evidence remains bound to its recorded implementation
inputs; the reset-compatible top has separate local qualification.

**October 1 update:** the hosted retries (`results/hosted_ci_retry_20261001.json`)
at `2e23f11` passed test, RTL mutations, GDS/physical metrics, the unmodified
official precheck and functional gate-level tests. Their design and verification
inputs match local committed `1fb5bc8`; its later packaging/fixture additions
are outside these runs. The artifacts are retained locally. The blocked runs
above remain historical infrastructure evidence.

**October 2 recheck:** the current criteria record (`results/competition_criteria_recheck_20261002.json`)
confirms the challenge/rules text is unchanged from October 1 apart from
whitespace, and the linked CMOS5L branch still resolves to `b86a2a7`. The
quoted promotional announcement adds no new requirement. The design meets the
technical scope within its documented limits; public release and final entry
remain outstanding. The [fresh digital replay](../../../results/digital_simulation_20261001.json)
passes. The subsequent [live comparison](live-debugging-pilot-review.md) also
confirms operation in simulation but supplies no demonstrated advantage over
the capable generic callback, and no award prediction.

**October 2 ASIC supplement:** the pre-silicon record (`results/presilicon_validation_20261002.json`)
adds all seventeen MCP23017 application cases on the exact hosted routed
netlist, with all traces identical to RTL, and five mapped input-chain reviews
with thirty passing timing paths. These reuse unchanged production inputs.
The [validation summary](../../presilicon-validation.md) distinguishes functional
simulation from nominal-RC static timing and records the simulator's unsupported
SDF sequential timing checks. The normal reviewer command does not rerun this
supplement.

## Release inventory

The [local release candidate](release-candidate.md) and its
[completion record](../../../results/release_candidate.json) identify the newer
September package. The October hosted evidence (`results/hosted_ci_retry_20261001.json`)
is saved separately and must be included in the final release inventory. The
table and member counts below retain the earlier audit's artifact identities.

The September 26 release audit remains historical. Its reviewer archive covers
SPI/UART, so it is insufficient by itself for today's EEPROM headline. The
current inventory includes the following separately identified material:

| Material | Release treatment |
| --- | --- |
| October pre-silicon supplement | The [checked local archive](presilicon-evidence-package.md) includes current hosted layout files and additional mapped application/timing evidence, with exact committed source and attribution. This is saved evidence, not a self-contained rerun kit or a new physical-flow execution. |
| Full repository history and current datasheet | Publish a reviewed, committed source revision with Apache-2.0, NOTICE, attribution and clone/reproduction instructions. ZIP source alone omits declaration history needed by the reviewer. Uncommitted I2C work stays excluded. |
| EEPROM-first reviewer evidence | `reviewer-eeprom-evidence-76aab7d.zip` contains the validated EEPROM/SPI/UART result and complete Zephyr source/extract/license set. The [packaging record](../../../results/reviewer_eeprom_evidence.json) identifies all members; this is saved evidence, not a new execution. |
| Official physical evidence | Retain the exact `physical-evidence-83f1680.zip` bundle and its provenance/notices. Rechecked locally. Actions copies expire December 23, before the deadline, so publish durable copies. |
| Latest optional bench firmware | Use `eeprom-bringup-preparation-ac7747a.zip`, covering eleven images, seven case bundles and complete notices. This supersedes the old nine-image artifact for the current fixture. |
| Reset-compatible implementation | Retain the fresh qualification reports, final views and integration evidence identified in [the reset review](reset-qualification-review.md). Keep the earlier top's artifacts separate. |
| Earlier reset/pre-hardware evidence | Retain `prehardware-readiness-2d3838e.zip`, including final and exploratory records, with the current source/docs. It is an evidence overlay, not a standalone toolchain. |

The audit records exact asset paths and hashes. At the original September audit,
no assets or repository had been made public. The repository was briefly public
on October 1, then returned to private at the user's request; private visibility
was rechecked October 2. Public release and final entry remain outstanding.
Downloaded toolchains, Docker images, vendor PDFs and the
older Linux-derived generated experiments with incomplete notice packaging
are excluded. Do not publish a catch-all archive of `build/`.

The new reviewer archive has 186 members, including all 165 unchanged result
files. Of those result files, 163 have historical digest bindings; two ancillary
simulator files are newly inventoried and are not retrospectively authenticated.
The runtime-notice supplement records the local image-ID difference and matching
filesystem layers, package versions and compiler identity. All member hashes and
ZIP CRCs pass. The record discloses these limits rather than replacing the old
provenance or claiming a fresh experiment.

## Completion gates

Public availability and entry submission come from the brief. The CI and
shuttle-interface items below are our engineering release/sign-off work; the
brief does not add a mandatory recent Actions badge or physical FPGA result.

1. Publish the reviewed source and selected attributed evidence with durable
   links, then test anonymous cloning and the documented reviewer command.
2. Bind the final release revision to the successful October hosted checks and
   include the new evidence in the release inventory. Repeat affected checks
   only when executable inputs or template requirements change; preserve the
   separately identified local and hosted physical passes.
3. Close the actual shuttle interface contract before final silicon sign-off.
   If it needs an RTL change, repeat the affected verification and physical
   flow. Do not substitute the FPGA wrapper's behavior for ASIC evidence.
4. Check the final form and any rule/template updates when issued, supply the
   current datasheet and evidence, and submit by the stated deadline. Record
   the actual receipt; a prepared draft is not a submitted entry.

Optional FPGA measurements can strengthen the practical demonstration. They
remain separate from the public-source and submission obligations, and their
purchase/assembly gates must be met before connecting equipment.
