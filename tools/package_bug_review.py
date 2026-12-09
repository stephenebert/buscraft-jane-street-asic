#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package the saved implementation audit without rerunning or changing it."""
import argparse
import hashlib
import json
import stat
import sys
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.package_controller_review import (
    BASELINE, VM_SHA, encode, git, regular, require, safe_name, sha, verify,
)

RESULT = "results/implementation_bug_review_20261017.json"
EVIDENCE = "build/bug-audit-20261017-01"
RUNS = ("final-micropython-128k", "final-micropython-256k", "final-cpython")
INTERMEDIATE = ("micropython-128k", "micropython-256k", "cpython")
RTL = ("src/flex_core.v", "src/flex_loader.v", "src/flex_top.v")
READING = (
    "LICENSE", "NOTICE", RESULT, "docs/archive/reviews/implementation-bug-review.md",
    "experiments/micropython_controller/README.md",
    "tools/package_controller_review.py", "tools/package_bug_review.py",
    "test/test_package_bug_review.py",
)
RUNTIME = {
    "release": "buscraft-review-2026-10-17-controller",
    "url": "https://github.com/stephenebert/buscraft/releases/tag/buscraft-review-2026-10-17-controller",
    "asset": "buscraft-controller-evidence-546a682.zip",
    "archive_sha256": "455470e0a34d47041c01d560d616face6d64d311aecf3ef48baae83ab0c603dd",
    "binary_member": "runtime/micropython",
    "binary_sha256": VM_SHA,
    "source_members": "runtime/sources/*.tar",
    "license_members": ["runtime/LICENSE", "runtime/ATTRIBUTION.md"],
    "platform": "Linux aarch64, dynamically linked glibc ELF; not a macOS executable",
    "scope": "Optional for fresh execution; the standard-library saved-observation audit needs no runtime archive.",
}


def load(path):
    return json.loads(path.read_text())


def checked_map(base, mapping):
    require(isinstance(mapping, dict) and mapping, "Missing file-hash map")
    for name, expected in mapping.items():
        require(sha(regular(base, name)) == expected, "Saved evidence differs: " + name)


def check_capture(root, evidence_root):
    """Check the frozen result and every captured final source before packaging."""
    result = load(regular(root, RESULT))
    require(result["status"] == "fixed_and_verified_locally"
            and result["frozen_hardware_baseline"] == BASELINE
            and result["production_rtl_modified"] is False,
            "Unexpected audit identity or hardware change")
    require(set(result["controller_runtime_runs"]) == set(RUNS),
            "Expected three final runtime captures")
    checked_map(evidence_root, result["evidence_files"])
    evidence = evidence_root / EVIDENCE
    closure = load(regular(evidence, RUNS[0] + "/sources.json"))
    require(len(closure) == 27, "Expected complete 27-file runtime closure")
    for run in RUNS:
        require(load(regular(evidence, run + "/sources.json")) == closure,
                "Final runtime source closures differ: " + run)
        checked_map(evidence / run / "source", closure)
    # Intermediate passes are historical attempts, not qualification of current code.
    for run in INTERMEDIATE:
        sources = load(regular(evidence, run + "/sources.json"))
        checked_map(evidence / run / "source", sources)
    checked_map(evidence / "final-source", result["source_sha256"])
    return result, closure


def check_outcomes(result, evidence_root):
    """Re-read saved test outcomes and raw pin traces; do not overwrite receipts."""
    require(not sys.flags.optimize, "Run saved-observation auditors without Python -O")
    from experiments.micropython_controller.audit import audit
    from experiments.micropython_controller.compare import compare

    regression = result["software_regression"]
    junit = regular(evidence_root, regression["junit"]["path"])
    require(sha(junit) == regression["junit"]["sha256"], "JUnit checksum differs")
    tests = list(ET.parse(junit).iter("testcase"))
    require(len(tests) == regression["passed"] == 448
            and all(t.find(k) is None for t in tests for k in ("failure", "error", "skipped"))
            and all(regression[k] == 0 for k in ("failures", "errors", "skips")),
            "Software regression is incomplete or failed")
    folder = evidence_root / EVIDENCE
    audits = {run: audit(folder / run) for run in RUNS}
    require(all(row["passed"] and row["cases"] == 13 and row["source_files"] == 27
                for row in audits.values()), "Final runtime audit differs")
    require(audits[RUNS[0]]["memory_after_gc"] == {"allocated": 93696, "free": 35840},
            "Final 128 KiB memory checkpoint differs")
    comparisons = {run: compare(folder / run, folder / RUNS[2]) for run in RUNS[:2]}
    rtl = load(regular(folder, "rtl/result.json"))
    require(rtl["production_changes"] is False
            and rtl["new_execution"]["case_count"] == 524288
            and len(rtl["new_execution"]["negative_controls"]) == 3,
            "Bounded RTL result differs")
    checked_map(folder / "rtl", rtl["files"])
    require("PASS exhaustive instruction transition cases 524288" in
            regular(folder, "rtl/run.log").read_text(), "RTL pass log missing")
    firmware = load(regular(folder, "firmware/summary.json"))
    require(firmware["valid_images_unchanged"] == 31, "Firmware comparison differs")
    checked_map(folder / "firmware", firmware["evidence_sha256"])
    return {"software_tests": len(tests), "runtime_audits": audits,
            "runtime_comparisons": comparisons, "rtl_transitions": 524288,
            "rtl_mutations_detected": 3, "firmware_images_unchanged": 31}


def corpus_files(evidence_root):
    """Select this audit only, retaining failures and excluding rebuildable caches."""
    base = evidence_root / EVIDENCE
    require(base.is_dir() and not base.is_symlink(), "Missing audit corpus")
    included, excluded = {}, {}
    for path in sorted(base.rglob("*")):
        parts = path.relative_to(base).parts
        if parts[0] == "venv" or "__pycache__" in parts:
            continue
        require(not path.is_symlink(), "Linked audit entry: " + str(path))
        if path.is_dir():
            continue
        require(path.is_file(), "Nonregular audit entry: " + str(path))
        name = path.relative_to(evidence_root).as_posix()
        safe_name(name)
        if "sim_build" in parts or path.suffix in (".vvp", ".pyc"):
            excluded[name] = {"sha256": sha(path), "bytes": path.stat().st_size,
                              "reason": "Generated simulator executable/cache; source and raw observations retained"}
        else:
            included[name] = path
    return included, excluded


def readme(commit):
    return f"""# Buscraft implementation review

This additive packet binds repaired software at `{commit}` to the recorded
bug audit. The hardware baseline remains `{BASELINE}`. Earlier releases,
failed observations and intermediate repairs remain unchanged. No experiment
is run during packaging; this packet preserves and rechecks saved observations.

The result in `source/{RESULT}` is the original capture record. Its
`committed: false`, `pushed: false` and local-only notes describe capture time.
`SOURCE.json` records the later package commit. The release's `RELEASE.json`
records its publication state; neither rewrites the earlier observation.

## Verify and inspect

With Python 3.10+ and a full checkout:

```sh
python3 -B tools/package_bug_review.py verify /path/to/bug-review.zip
```

Extract the verified ZIP into a new directory. From that directory:

```sh
PYTHONPATH=source python3 -B source/tools/package_bug_review.py audit . --output /path/to/new-audit.json
```

The audit is read-only to the packet. It hashes the complete extracted inventory,
checks the 448-test JUnit record, independently decodes all three final 13-case
pin captures, compares public traces and checks the bounded RTL/tooling receipts.
It does not re-execute tests or establish independent authorship. The output
path must be new and outside the extracted packet. No simulator, runtime binary
or network is needed for saved-observation inspection.

The final runs are under `evidence/{EVIDENCE}/final-*`. The same folder retains
the earlier failing controls and intermediate passes; those do not qualify the
final repair. All final 27-file source snapshots and the intermediate snapshots
are included. `MANIFEST.json` binds bytes, modes and origins; `SOURCE.json`
records intentional cache exclusions. `source/` includes the committed audit
dependencies and changed sources; use the complete release Git bundle for the
full repository and test suite.

## Results and scope

Five classes of software defects were repaired: unbounded input collection,
stale GPIO event acceptance, incomplete transport cleanup, clock shutdown
following a failed reset assertion, and empty direct-API timing domains.
448 software tests pass. The 13-case controller workload passes under CPython
and Unix MicroPython at 128 KiB and 256 KiB, with identical public traces.
The final 128 KiB checkpoint has 35,840 bytes free after collection; this is
not a peak bound or a physical-board RAM measurement. The separate RTL check
passes 524,288 instruction transitions across eight constructed states and
detects three deliberate defects in copied RTL. It is not exhaustive over
all states or a reachability proof. Thirty-one firmware images remain identical.

## Fresh execution

Follow `source/experiments/micropython_controller/README.md` in the full checkout.
The exact Linux aarch64 MicroPython executable, pinned upstream source archives
and license notices are retained in the earlier controller review asset:

- Release: {RUNTIME['url']}
- Asset: `{RUNTIME['asset']}`
- SHA-256: `{RUNTIME['archive_sha256']}`
- Binary member: `{RUNTIME['binary_member']}`, SHA-256 `{VM_SHA}`
- Source/license members: `runtime/sources/*.tar`, `runtime/LICENSE`,
  `runtime/ATTRIBUTION.md`.

That private draft requires authorized access. This packet does not duplicate
or redistribute its runtime binary. Authored sources retain LICENSE and NOTICE.
Recorded original commands contain capture-time paths; restore the documented
runtime/container dependencies and select new output paths for fresh execution.

## Limits

Unix MicroPython runs against an SDK-shaped facade and digital RTL. The final
matrix does not run the installed board SDK, RP2350 port, USB or physical pins.
The older RP2350 memory study used earlier source hashes. Exception controls
test software behavior, not electrical fault recovery. A successful reset API
call is not a physical reset measurement. GPIO timestamps bound the observation
window but establish neither causality nor overflow freedom. No new placement,
routing, SDF, thermal, board or silicon measurement is part of this audit.
"""


def package(root, evidence_root, commit_arg, output):
    commit = git(root, "rev-parse", "--verify", commit_arg + "^{commit}").decode().strip()
    require(not output.exists() and output.suffix == ".zip", "Use a new ZIP path")
    result, closure = check_capture(root, evidence_root)
    outcomes = check_outcomes(result, evidence_root)
    payload, excluded = corpus_files(evidence_root)
    require(set(result["evidence_files"]) <= set(payload), "A bound receipt was excluded")
    selected = set(closure) | set(result["source_sha256"]) | set(result["unit_test_source_sha256"]) | set(READING)
    expected = {}
    for mapping in (closure, result["source_sha256"], result["unit_test_source_sha256"]):
        for name, digest in mapping.items():
            require(name not in expected or expected[name] == digest, "Conflicting source hash: " + name)
            expected[name] = digest
    files = {}

    def add(name, value, origin, mode=0o644):
        safe_name(name)
        require(name not in files, "Duplicate payload member: " + name)
        files[name] = (value, origin, mode)

    source_hashes = {}
    for name in sorted(selected):
        data = git(root, "show", commit + ":" + safe_name(name))
        require(regular(root, name).read_bytes() == data, "Source differs from commit: " + name)
        digest = hashlib.sha256(data).hexdigest()
        require(name not in expected or expected[name] == digest, "Audited source differs from commit: " + name)
        if name in RTL:
            require(git(root, "show", BASELINE + ":" + name) == data, "Frozen RTL differs: " + name)
        source_hashes[name] = digest
        add("source/" + name, data, "commit:" + commit + ":" + name)
    for name, path in payload.items():
        add("evidence/" + name, path, "saved:" + name)
    source = {
        "schema": "buscraft-bug-review-v1", "source_commit": commit,
        "source_tree": git(root, "rev-parse", commit + "^{tree}").decode().strip(),
        "frozen_hardware_baseline": BASELINE, "source_sha256": source_hashes,
        "final_runtime_source_sha256": closure, "runtime_reference": RUNTIME,
        "capture_record": RESULT, "capture_record_sha256": sha(root / RESULT),
        "capture_metadata_is_historical": True, "preserved_intermediate_runs": list(INTERMEDIATE),
        "excluded_generated_files": excluded,
        "excluded_directories": [EVIDENCE + "/venv", "all __pycache__ directories"],
        "verification_summary": {"software_tests": outcomes["software_tests"],
            "runtime_runs": 3, "cases_per_run": 13, "matching_runtime_comparisons": 2,
            "rtl_transitions": 524288, "rtl_mutations_detected": 3,
            "firmware_images_unchanged": 31},
    }
    add("SOURCE.json", encode(source), "package identity")
    add("README.md", readme(commit).encode(), "package instructions")
    manifest = {"schema": "buscraft-bug-review-files-v1", "files": {}}
    for name, (value, origin, mode) in sorted(files.items()):
        manifest["files"][name] = {
            "bytes": value.stat().st_size if isinstance(value, Path) else len(value),
            "sha256": sha(value) if isinstance(value, Path) else hashlib.sha256(value).hexdigest(),
            "mode": mode, "origin": origin,
        }
    add("MANIFEST.json", encode(manifest), "archive manifest")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, (value, _, mode) in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2026, 10, 17, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            if isinstance(value, Path):
                with value.open("rb") as src, archive.open(info, "w") as dst:
                    for block in iter(lambda: src.read(1024 * 1024), b""):
                        dst.write(block)
            else:
                archive.writestr(info, value)
    return dict(verify(output), source_commit=commit, source_files=len(selected),
                frozen_hardware_baseline=BASELINE, previous_evidence_preserved=True)


def audit_packet(folder):
    manifest = load(regular(folder, "MANIFEST.json"))
    require(manifest["schema"] == "buscraft-bug-review-files-v1", "Wrong packet schema")
    actual = set()
    for path in folder.rglob("*"):
        require(not path.is_symlink(), "Linked extracted member")
        if path.is_dir():
            continue
        require(path.is_file(), "Nonregular extracted member")
        actual.add(path.relative_to(folder).as_posix())
    require(actual == set(manifest["files"]) | {"MANIFEST.json"}, "Extracted inventory differs")
    for name, entry in manifest["files"].items():
        path = regular(folder, name)
        require(path.stat().st_size == entry["bytes"] and sha(path) == entry["sha256"],
                "Extracted bytes differ: " + name)
        require(path.stat().st_mode & 0o777 == entry["mode"], "Extracted mode differs: " + name)
    identity = load(regular(folder, "SOURCE.json"))
    require(identity["schema"] == "buscraft-bug-review-v1"
            and identity["frozen_hardware_baseline"] == BASELINE,
            "Extracted identity differs")
    checked_map(folder / "source", identity["source_sha256"])
    result, closure = check_capture(folder / "source", folder / "evidence")
    require(closure == identity["final_runtime_source_sha256"], "Packaged runtime closure differs")
    for mapping in (closure, result["source_sha256"], result["unit_test_source_sha256"]):
        require(all(identity["source_sha256"].get(name) == digest
                    for name, digest in mapping.items()), "Packaged source differs from audited source")
    require(sha(folder / "source" / RESULT) == identity["capture_record_sha256"],
            "Capture record differs")
    outcomes = check_outcomes(result, folder / "evidence")
    return {"passed": True, "source_commit": identity["source_commit"],
            "files_verified": len(actual), "outcomes": outcomes,
            "limits": "Read-only audit of saved observations; no fresh execution or physical qualification."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    build = actions.add_parser("build")
    build.add_argument("--source-commit", required=True)
    build.add_argument("--evidence-root", type=Path, default=ROOT)
    build.add_argument("--output", type=Path, required=True)
    check = actions.add_parser("verify")
    check.add_argument("archive", type=Path)
    audit = actions.add_parser("audit")
    audit.add_argument("folder", type=Path)
    audit.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "build":
        report = package(ROOT, args.evidence_root.resolve(), args.source_commit, args.output.resolve())
    elif args.action == "verify":
        report = verify(args.archive.resolve())
    else:
        folder, output = args.folder.resolve(), args.output.resolve()
        require(not output.exists() and folder not in output.parents and output != folder,
                "Use a new audit output path outside the extracted packet")
        report = audit_packet(folder)
        with output.open("x") as stream:
            stream.write(encode(report).decode())
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
