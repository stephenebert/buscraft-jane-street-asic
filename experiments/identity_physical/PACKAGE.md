# Portable candidate qualification packet

`tools/package_identity_supplement.py` creates a new additive packet for the
identity/readback RTL. The earlier `package_buscraft40.py`, historical packet,
physical archive and build binding remain unchanged. This packet preserves the
candidate qualification; the release's later main adapter tests and source
snapshot are separate evidence.

The archive is `buscraft-identity-evidence.tar.gz`. Its independently published
file inventory is `results/buscraft_identity_evidence_manifest.json`, schema
`buscraft-identity-evidence-v1`. The final build is retained in
`build/identity-evidence-package-03/`; its SHA-256 is
`a9fb892fc0a40366b93d583e83296fb099a6b44a21f9b75cce468e427cc5eefe`
(121,506,187 bytes). The inventory's SHA-256 is
`ceed03e8ae50e8c06911b2ca0e27d1a32b4b9463f85e0da2bea08f3909518ea3`.

The packet holds 6,337 logical files (1,564,092,280 bytes), with identical bytes
stored once. It includes all 107 independently bound physical audit files,
final GDS/LEF/netlist/powered netlist/DEF/SDC/SPEF/SPICE, raw three-corner STA,
all 199 official precheck artifacts, original 11-test gate results and public
traces, identity/UART/sequence comparison records, ownership formal outputs,
host and MicroPython evidence, and complete candidate sequence evidence trees.
Preliminary and failed attempts remain present, including the failed physical
preflight, host attempts, first gate comparison, sequence observer attempts,
and earlier Linux comparators. Successful full-flow stage scratch outside the
audit closure is omitted. Python caches and Git administrative data are omitted.

Report and log bytes are unchanged. Historical absolute paths remain provenance
and are mapped to `candidate/<original repository-relative path>` by the inventory.
The original candidate checkout is not needed for verification or restoration.
Recorded symlinks are represented by independent regular files containing their
target bytes. The inventory retains the original link target and the included
target path. This avoids installing historical absolute links. No reported
command is executed by verification. The packet includes the PDK license for
retained technology files. Complete external CAD/runtime images and kernel build
volumes are outside this packet; original dependency provenance and the earlier
release's dependency/source packet remain applicable to execution.

Use the file inventory from the release source. The current build record pins
its digest. The verifier requires this separate inventory so it can detect missing
evidence even if someone also edits the inventory inside the archive.

```sh
python3 -B tools/package_identity_supplement.py verify \
  --bundle build/identity-evidence-package-03/buscraft-identity-evidence.tar.gz \
  --manifest results/buscraft_identity_evidence_manifest.json

python3 -B tools/package_identity_supplement.py restore \
  --bundle build/identity-evidence-package-03/buscraft-identity-evidence.tar.gz \
  --manifest results/buscraft_identity_evidence_manifest.json \
  --output build/identity-evidence-restored-new

python3 -B build/identity-evidence-restored-new/verifier/package_identity_supplement.py \
  verify-restored --output build/identity-evidence-restored-new \
  --manifest results/buscraft_identity_evidence_manifest.json
```

Build/restore require new output directories and preserve failures. Archive
verification rejects duplicate JSON keys, unsafe names, unexpected/duplicate/
missing/nonregular members, length or digest mismatches, changed qualified
anchors and incomplete physical/precheck/gate bindings. Restoration checks every
file again. It does not follow links, need Git, access a sibling checkout, fetch
dependencies, or rerun qualification.

The package was fully restored to `build/identity-evidence-restored-02/`. The
standalone restored verifier passed with an audit hook rejecting every file
access outside that tree and the separately published inventory. The hook
permitted 12,728 accesses. `build/identity-evidence-controls-02/result.json`
also records rejection of one-byte edits to a restored final netlist, official precheck XML,
and gate public-port VCD. Every original restored file was put back and the full
verification passed afterward. Ten unit tests exercise archive corruption,
edits to the inventory, missing or duplicate members, unsafe paths,
concurrent archive replacement and output preservation.
The controls can be repeated on a disposable restored copy:

```sh
python3 -B -m unittest discover -s test -p 'test_package_identity_supplement.py' -v
python3 -B experiments/identity_physical/package_controls.py \
  --restored build/identity-evidence-restored-new \
  --manifest results/buscraft_identity_evidence_manifest.json \
  --output build/identity-evidence-controls-new
```

The original local build command is retained for reproducibility, although
reviewers need only the archive, published inventory and standalone verifier.

```sh
python3 -B tools/package_identity_supplement.py build \
  --candidate ../buscraft-bringup-exploration \
  --pdk-license ../protocol-emulator-asic/build/physical-closure-tools/pdk/LICENSE \
  --output build/identity-evidence-package-new
```

This verifies retained evidence integrity and its qualification bindings. It
does not produce a fresh physical run, SDF simulation, board test or silicon
measurement. Physical timing remains three cell PVT corners with nominal RC;
the gate sequence coverage remains the recorded 16 representative frames.
