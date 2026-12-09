# Consolidated local release review

> Historical **`legacy-v1`** release. This nine-chapter package and its mapped
> circuit replay belong to the single-engine design at
> `c23ef8aecb6926b8cb5cf50fa44df7f374e9a855`. Reproduce it from that commit. The
> selected two-engine design uses the separate
> [flex release workflow](../../../demo/submission/FLEX-README.md); its receipts do
> not turn these older results into evidence for a different circuit.

October 4, 2026. This candidate brings the corrected transaction-lifetime
firmware, recipe qualification, automatic regression reduction, fresh mapped
circuit replay, five earlier applications, a guided walkthrough and instructions into one local source handoff.
Publication and
competition submission are not authorized or performed by this consolidation.

## Candidate scope

The default MCP23017 trigger is the 64-word compiler in
[`experiments/transaction_lifetime/program.py`](../../../experiments/transaction_lifetime/program.py).
It returns to START search on controller NACK after byte zero, so unrelated
traffic cannot finish a terminated read's pending count. Production RTL is
unchanged. The original 61-word compiler remains intact for its historical
records and as the failing control in the reduction demonstration.

The [reviewer command](../../../demo/reviewer/README.md), with `--fresh-runtime`,
prepares a committed, full-history detached checkout, rebuilds the pinned
Linux ARM64 dependencies
with Docker build caching disabled, and executes nine experiment chapters in a
fresh offline container on the supported Apple-silicon macOS/local-Docker
route. Its fresh outputs are distinct from saved historical records:

| Current output | Required evidence |
| --- | --- |
| `result/walkthrough/` | Guided presentation bound to fresh MCP source, raw traces and audit; explicit host/ASIC roles |
| `result/recipe-preflight/` | Five compiled recipes, a supplied repaired HEX and two rejected controls; 960 fresh cases |
| `result/repair-routed/` | Repaired64 and original61 on fresh RTL and exact routed netlist: 480 cases; 240 identical trace pairs; known defect retained |
| `result/trigger-repair/` | 112 recognition, 24 transaction-lifetime and 84 native-handler cases; independently checked corrected firmware and pin evidence |
| `result/witness-reduction/` | Both reducer search orders; 81-to-45-bit known-failure reduction; three smaller-neighbor checks; original-failure and repaired-pass replay |
| `result/mcp23017-autonomous/` | 36 original autonomous cases |
| `result/eeprom/` | 18 EEPROM cases and native-source/saved-trace audits |
| `result/mcp23017/` | 17 interrupt-effect cases and independent receipt audit |
| `result/spi/` and `result/uart/` | Preserved supporting demonstrations rerun from the candidate |

The [earlier repair study](../notes/transaction-lifetime-review.md) and
[reduction study](../notes/witness-reduction-review.md) already have their own recorded
passing evidence. Those records establish the underlying experiments, not
completion of this consolidation's fresh dependency build and clean-checkout
run. Earlier reviewer releases, failed original traces and physical evidence
are preserved under their existing identities.

## How to verify a release handoff

This source document defines the scope and required checks; it does not certify
an execution. The generated handoff README and package receipt identify the
accepted run, if one has completed. Check those against the run's
`source-revision.txt`, `source-tree.txt`, `host-status.txt` and
`result/report.json`. A failed or incomplete run retains its logs and cannot
be treated as accepted evidence.

The main report uses schema `protocol-reviewer-v7`, with `recipe_preflight`,
`repair_routed`, `trigger_repair`, `witness_reduction` and the five preserved
demonstration keys, plus a separately bound `walkthrough` receipt. Acceptance
requires successful wrapper completion, all nine child results and their
independent audits, and matching source/artifact hashes. The release receipt
must bind the actual tested commit/tree, runtime manifest and rebuilt image,
combined report, complete source/notice inventory, evidence archive and local
Git bundle. The tested commit must be the commit supplied by the handoff;
source changes require a new execution.

`result/current-physical-binding.json` compares the October hosted physical
audit's design-input hashes with this run's source. It supports reuse of the
recorded physical result for unchanged design inputs. It is not a physical
flow execution. Fresh current-firmware replay is separately required in
`result/repair-routed/`, with pinned physical inputs, identical RTL/routed raw
observations, the 120-case positive and 120-case original-defect matrices on
both implementations, and independently reconstructed verdicts. It has no SDF
back annotation and does not extend existing static timing claims.

## Source and licensing boundaries

The candidate is prepared in a separate local checkout. Its source inventory
retains the existing repository history and application additions, while
excluding the unrelated development files `test/test_i2c_target.py`,
`tools/check_i2c_target.py`, `tools/i2c_target_program.py` and
`results/i2c_target_checks.json`. Ignored build products and host environments
are not source inputs. The handoff manifest records included paths and hashes; no
source-count claim is inferred from older audits.

The root [Apache-2.0 license](../../../LICENSE), [NOTICE](../../../NOTICE), explicit GPL file
headers and full GPL text remain present. Generated native evidence must
retain each authentic upstream source, unchanged excerpt, separately identified
shim, complete license and attribution beside its executable. The
[third-party inventory](../../third-party-materials.md) distinguishes these terms
from project-authored firmware and RTL. The minimal IHP cell models travel
with the source under their included
license and provenance manifest. Downloaded runtime images/tool archives and
complete PDK caches remain outside the local source/evidence distribution.

## Review limits

The ASIC remains the reset-compatible 6×4-tile CMOS5L design targeting 20 MHz.
The recorded official-criteria check (`results/competition_criteria_recheck_20261002.json`)
reports a January 18, 2027 deadline. The repository remains private.

This is digital simulation and native excerpt execution with explicit shims,
not a complete Linux/Zephyr system or measured hardware. The known defect was
found by source inspection; the reducer does not establish automatic fault
discovery, a novel algorithm or superiority on unseen faults. Tempo passed
the original short-read traces. Historical routed/layout/timing results retain their original source identities.
This command adds functional mapped replay of the current 64-word program; it
does not rerun physical design, prove general RTL equivalence or qualify analog
timing. Existing ordinary-tool comparisons remain ties; recipe qualification is
a practical local workflow, not measured productivity or general superiority.
No physical prototype, purchase, publication or submission is included here.
