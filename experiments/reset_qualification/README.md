# Isolated reset candidate protocol qualification

This runner derives the exact-hash candidate from `../reset_compat/run.py`,
without editing production RTL or the original tests. It runs all 15 existing
protocol/loader test groups on the original design, retains the candidate's
expected failures under the original immediate-release pin contract, and then
runs the complete suite using a copied pin harness with a two-edge release
contract. Only reset bookkeeping and reset-output assertions are transformed;
the ISA reference and wire-level peers remain unchanged. The generated diff and
all original failures are preserved beside the report.

The candidate keeps outputs masked until the second rising edge after raw reset
release. The core resets on both of those edges. After edge two its reset idle
outputs are visible; ordinary host requests may then begin with the existing
bundled-data setup/hold contract. REQ remains zero through reset and both release
edges. A separate public-pin test exercises all four loader command classes at
the first permitted boundary and after one and seven additional idle clocks.

The full 18-case source-grounded EEPROM experiment then runs with the identical
candidate and copied pin harness. The original EEPROM test's embedded scope
string says unchanged RTL; the qualification report explicitly supersedes that
description because it selects the candidate RTL. The native old/fixed Zephyr
helper source, instruction program and wire assertions are unchanged.

Run from the repository root with the existing local venv/CAD suite and a
previously verified local source cache:

```sh
.venv/bin/python experiments/reset_qualification/run.py \
  --output build/reset-protocol-01 \
  --driver-source-dir build/reviewer-eeprom-container-03/result/eeprom/drivers
```

The output directory must be new. Each report inventories source and tool hashes,
commands, exact test identities, expected failure signatures and generated
artifacts. It also checks inputs and driver artifacts remain unchanged. No
hardware is opened and no upstream sources are downloaded. Passing RTL checks
do not establish physical timing, minimum reset pulse width, metastability
behavior or silicon operation, and do not promote the candidate.
