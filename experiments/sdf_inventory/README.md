# Retained SDF inventory

Inspect the three local and three hosted final SDF files without running a
simulator or rebuilding the chip. This is an additive provenance and structural
check of Buscraft; it leaves the existing physical qualification unchanged.

From the submission repository root, with Python 3.9 or later:

```sh
python3 -B experiments/sdf_inventory/verify.py --output build/sdf-inventory-review
```

Use a new output directory. No Docker, PDK installation or downloads are needed;
allow a few minutes. The command verifies both archive inventories, rejects unsafe
members, binds the corrected source to the follow-up packet and checks the
unchanged qualification receipts. It reproduces the historical checker defect,
then runs six inventories, seven original rejection controls and twelve new
traversal/shape controls. Five archive controls also run. Read
`build/sdf-inventory-review/verification.json` and `report.json` for the results.

The original archive is indexed by `results/sdf_inventory.json`. It contains original
SDF and netlist bytes, the cell-model port declarations, prior qualification and
hosted execution receipts, licenses, the audit sources, and parser-development
observations. It and the original reports are historical, byte-unchanged records.
The small `results/sdf_inventory_followup.json` packet contains the corrected
checker, fresh reports and defect reproduction; it references the original
archive for the raw inputs. Current source is compared with the follow-up packet,
never required to equal the old buggy source.

The current restoration wrapper is recorded separately in
`results/evidence_source_policy.json`; the auditor remains bound to the correction
packet. An edit to this README is reported as documentation drift, not a changed
experiment. Archived documentation is still checked byte for byte. Neither a
prose edit nor a wrapper maintenance update replaces the retained packets.

`run.py` can audit the restored input directory directly:

```sh
python3 -B experiments/sdf_inventory/run.py \
  --root build/sdf-inventory-review/original \
  --output build/sdf-inventory-review/recomputed.json
```

`package_followup.py` seals an already audited correction capture and refuses
to replace existing result files. `package.py` is the retained historical
packager. Neither command builds the chip.

## What is checked

- SDF identity, version, top module, timescale and declared PVT corner.
- Parsed instance names and cell types against the qualified flat netlist.
- Every retained interconnect pair's pins and equal connected net names.
- IOPATH pin names against the retained cell-model declarations; the 128
  disconnected clock-load outputs are recorded as exceptions.
- Exact retained counts of delay and timing-check entries, including empty
  reset IOPATH delay slots.
- The retained OpenSTA hierarchy and scalar-delay shapes; unknown or
  list-headed containers are rejected instead of silently skipped.
- Local/hosted equality after replacing only the single `DATE` header.

All six files contain 30,200 named timed instances. The six listed physical or
constant cell types omitted from the SDF account for the other 46,396 netlist
instances. The omitted types and counts remain explicit in the report.

The hosted SDF hashes were recorded by the original hosted execution receipt.
The local SDF hashes are **new observations of retained run files**: the old local
qualification hashed the netlist, but did not hash its SDF exports. The audit does
not retrospectively change that qualification.

## Corrected defect

The old `walk()` skipped a first child that was itself a list. The old checker
accepted wrapped bad INTERCONNECT/IOPATH pins and deleted entries with rebound
hashes. `regressions.py` recreates twelve mutations of the actual typical export:
the historical checker incorrectly accepts ten, and rejects the two direct
wrong-pin controls. The corrected checker rejects all twelve. Deleted-entry
cases exercise required inventory counts, including a removed IOPATH from a
multi-arc cell whose surrounding syntax remains valid.

Original and corrected results are kept separately. Restoring the old code for
this narrow reproduction does not treat it as the current verification entry.

## Scope

The parser covers the retained OpenSTA export structure. It is not a general SDF
validator and does not fully check numeric delay semantics, conditional
expressions, library arc completeness, model timing-check support or simulator
annotation. Matching these files does not establish a timing simulation pass.
Existing gate tests remain functional without SDF; no board or silicon
measurements exist. See [the review](../../docs/archive/reviews/sdf-review.md).

## Provenance

The chip and auditor are project material under Apache-2.0. The retained
`sg13cmos5l_stdcell.v` is Copyright 2024 IHP PDK Authors, Apache-2.0, from
IHP-Open-PDK `2bbec755dc67ca3db0261c3d6163e15735d66710`. The archive preserves the
original model header, PDK `SOURCES`, IHP license, and project LICENSE/NOTICE.
The generated SDF identifies OpenSTA 2.7.0 as its producer; no OpenSTA source is
included. Exact file hashes and original execution identities are retained in
the file inventory and receipts.
