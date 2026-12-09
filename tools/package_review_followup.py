#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Preserve and recheck the implementation-review follow-up as an additive packet."""
import argparse
import hashlib
import json
from pathlib import Path
import stat
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.package_controller_review import BASELINE, encode, git, regular, require, safe_name, sha, verify

RESULT = "results/implementation_review_followup_20261017.json"
EVIDENCE = "build/claude-followup-20261017-01"
RUNS = ("controller-micropython-128k", "controller-cpython")
READING = ("LICENSE", "NOTICE", RESULT, "tools/package_controller_review.py",
           "tools/package_review_followup.py", "test/test_package_review_followup.py",
           "docs/archive/reviews/implementation-review-followup.md", "docs/release-regression.md",
           "experiments/micropython_controller/README.md")
RTL = ("src/flex_core.v", "src/flex_loader.v", "src/flex_top.v")


def load(path):
    return json.loads(path.read_text())


def checked_map(base, mapping):
    require(isinstance(mapping, dict) and mapping, "Missing hash map")
    for name, digest in mapping.items():
        require(sha(regular(base, name)) == digest, "Saved bytes differ: " + name)


def references(value):
    """Only explicit path/checksum pairs are authoritative file references."""
    if isinstance(value, dict):
        if set(("path", "sha256")) <= set(value):
            yield value["path"], value["sha256"]
        for child in value.values():
            yield from references(child)
    elif isinstance(value, list):
        for child in value:
            yield from references(child)


def check_capture(result, evidence_root, capture_source):
    require(result["schema"] == "implementation-review-followup-v1"
            and result["status"] == "fixed_and_verified_locally"
            and result["frozen_hardware_baseline"] == BASELINE
            and result["production_rtl_modified"] is False, "Wrong capture identity")
    checked_map(capture_source, result["source_sha256"])
    for name, digest in references(result):
        require(name.startswith(EVIDENCE + "/"), "Unexpected receipt path")
        require(sha(regular(evidence_root, name)) == digest, "Receipt differs: " + name)
    base = evidence_root / EVIDENCE
    closure = load(regular(base, RUNS[0] + "/sources.json"))
    require(len(closure) == 27, "Incomplete controller source closure")
    for run in RUNS:
        require(load(regular(base, run + "/sources.json")) == closure,
                "Controller source closures differ")
        checked_map(base / run / "source", closure)
    return closure


def junit_passes(path):
    tree = ET.parse(path)
    cases = list(tree.iter("testcase"))
    require(cases and all(case.find(tag) is None for case in cases
                         for tag in ("failure", "error", "skipped")),
            "Incomplete or failing JUnit: " + str(path))
    require(all(int(suite.get(tag, "0")) == 0 for suite in tree.iter("testsuite")
                for tag in ("failures", "errors", "skipped")), "Failing JUnit suite totals")
    return len(cases)


def check_broad(base):
    """Count each underlying result rather than trusting the summary's pass count."""
    report = load(regular(base, "report.json"))
    require(report["status"] == "passed" and not report["source_changes_during_run"],
            "Broad regression failed or changed sources")
    require(report["source_before"]["tracked_file_sha256"] ==
            report["source_after"]["tracked_file_sha256"] and
            report["source_before"]["explicitly_included_file_sha256"] ==
            report["source_after"]["explicitly_included_file_sha256"], "Broad source hashes differ")
    modules = {row["path"]: row for row in report["modules"]}
    runs = {row["path"]: row for row in report["runs"]}
    excluded = {row["path"]: row for row in report["excluded"]}
    require(len(modules) == len(report["modules"]) == 155
            and len(runs) == len(report["runs"]) == 110
            and len(excluded) == len(report["excluded"]) == 45
            and not set(runs) & set(excluded)
            and set(modules) == set(runs) | set(excluded), "Missing or repeated broad module")
    require(all(modules[name] == row and row["kind"] in ("simulator", "fixture_cli")
                and row["reason"] for name, row in excluded.items()), "Undocumented exclusion")
    total = 0
    for name, row in runs.items():
        require(row["status"] == "passed" and row["returncode"] == 0 and
                not any(row[k] for k in ("failures", "errors", "skips")), "Module did not pass: " + name)
        require(row["sha256"] == modules[name]["sha256"] and
                row["kind"] == modules[name]["kind"], "Module identity differs: " + name)
        path = base / safe_name(name[:-3].replace("/", "__"))
        regular(path, "run.log")
        if row["kind"] == "pytest":
            count = junit_passes(regular(path, "junit.xml"))
        elif row["kind"] == "startup":
            detail = load(regular(path, "startup/report.json"))
            require(detail["status"] == "passed" and
                    all(c["status"] == "passed" for c in detail["cases"]), "Startup cases failed")
            checked_map(path / "startup", detail["artifact_sha256"])
            count = len(detail["cases"])
        elif row["kind"] == "native_session":
            detail = load(regular(path, "native-session/report.json"))
            require(detail["status"] == "passed" and detail["sources_unchanged"] is True
                    and detail["compile_returncode"] == 0 and
                    all(detail[k] == 0 for k in ("failures", "errors", "skips")), "Native session failed")
            checked_map(path / "native-session", detail["artifacts"])
            count = detail["tests"]
        else:
            raise ValueError("Unknown test runner: " + row["kind"])
        require(count == row["passed"] == row["cases"], "Module count differs: " + name)
        total += count
    require(report["totals"] == dict(cases=1554, passed=1554, failures=0, errors=0, skips=0)
            and total == 1554 and len(report["excluded"]) == 45, "Broad totals differ")
    return report


def check_detached(base):
    preparation = load(regular(base, "preparation.json"))
    checked_map(base / "tree", preparation["source_sha256"])
    for name in preparation["absent_from_detached_tree"]:
        require(not (base / "tree" / safe_name(name)).exists(), "Forbidden timing model present")
    for protocol in ("spi", "uart"):
        folder = base / "results" / protocol
        report = load(regular(folder, "report.json"))
        metrics = load(regular(folder, "rtl-metrics.json"))
        require(report["status"] == "passed" and report["cases"] == 2
                and not report["mismatches"], "Detached replay failed")
        require(report["source_hashes_before"] == report["source_hashes_after"] ==
                preparation["source_sha256"], "Detached source identity differs")
        guards = metrics["guards_active"]
        require(not guards["execution_attempts"] and not guards["import_attempts"] and
                all(guards[k] for k in ("import_blocker", "reference_constructor", "uart_generator")),
                "Detached guards inactive")


def check_outcomes(result, evidence_root):
    require(not sys.flags.optimize, "Run auditors without Python -O")
    from experiments.micropython_controller.audit import audit
    from experiments.micropython_controller.compare import compare
    base = evidence_root / EVIDENCE
    broad = check_broad(base / "broad-02")
    audits = {run: audit(base / run) for run in RUNS}
    require(all(row["passed"] and row["cases"] == 13 and row["source_files"] == 27
                for row in audits.values()), "Controller audit failed")
    require(audits[RUNS[0]]["memory_after_gc"] == result["controller"]["memory_after_gc"] ==
            {"allocated": 93952, "free": 35584}, "Memory checkpoint differs")
    comparison = compare(base / RUNS[0], base / RUNS[1])
    check_detached(base / "suite/detached-smoke-current-entrypoint")
    # This earlier run must remain a failure, including its raw JUnit observations.
    old = load(regular(base, "broad/report.json"))
    require(old["status"] == "failed" and old["totals"] ==
            dict(cases=1573, passed=1486, failures=44, errors=14, skips=29), "Initial failure was altered")
    return {"software_cases": broad["totals"], "software_modules": 110,
            "excluded_simulator_or_fixture_modules": 45,
            "controller_audits": audits, "controller_comparison": comparison,
            "detached_spi_cases": 2, "detached_uart_cases": 2,
            "initial_broad_failure_retained": True}


def corpus_files(evidence_root):
    """Keep raw tests and selected build fixtures; omit caches and private correspondence."""
    base = evidence_root / EVIDENCE
    included, excluded = {}, {}
    pico = load(regular(base, "mcp-pico-current/report.json"))
    pico_files = set(pico["firmware_sha256"])
    for path in sorted(base.rglob("*")):
        parts = path.relative_to(base).parts
        if "__pycache__" in parts or "venv" in parts:
            continue
        name = path.relative_to(evidence_root).as_posix()
        reason = None
        if path.name == "claude-feedback-ax.txt":
            reason = "Private review conversation; decisions and technical receipts are retained"
        elif parts[0] == "fixtures" and len(parts) > 2:
            reason = "Restored historical fixture tree; original release archives and restoration receipts identify it"
        elif parts[0] == "mcp-case-tests":
            reason = "Repeated generated test-fixture copies; raw test results and selected built fixtures retained"
        elif parts[0] == "mcp-pico-current" and len(parts) > 2 and parts[1] == "firmware" and "/".join(parts[1:]) not in pico_files:
            reason = "Cross-compiler intermediate/cache; final 60 firmware files and notices retained"
        elif "sim_build" in parts or path.suffix == ".pyc":
            reason = "Generated simulator cache; sources and raw observations retained"
        if path.is_symlink():
            require(reason is not None, "Linked corpus entry: " + str(path))
            excluded[name] = {"link_target": str(path.readlink()), "reason": reason}
            continue
        if path.is_dir():
            continue
        require(path.is_file(), "Nonregular corpus entry")
        if reason:
            excluded[name] = {"sha256": sha(path), "bytes": path.stat().st_size, "reason": reason}
        else:
            included[name] = path
    for name, digest in pico["firmware_sha256"].items():
        require(EVIDENCE + "/mcp-pico-current/" + name in included, "Final firmware omitted")
        require(sha(regular(base / "mcp-pico-current", name)) == digest, "Final firmware differs")
    checked_map(base / "mcp-fpga-current", load(base / "mcp-fpga-current/result.json")["artifact_sha256"])
    # Include pinned Linux snippets and their license, rather than relying on a local cache.
    broad = load(base / "broad-02/report.json")
    for name, digest in broad["dependencies"]["native_source_sha256"].items():
        path = regular(evidence_root, name)
        require(sha(path) == digest, "Native dependency differs")
        included[name] = path
    return included, excluded


def readme(commit):
    return f"""# Buscraft implementation-review follow-up

Source: `{commit}`. Frozen hardware: `{BASELINE}`.
This is an additive review packet. Existing releases and original observations
remain unchanged. The capture record's local-only flags describe its original
capture time; `SOURCE.json` identifies the later package commit.

Verify the archive with Python 3.10+ in the full repository:

```sh
python3 -B tools/package_review_followup.py verify /path/to/followup.zip
```

After verified extraction into a new folder, independently re-audit the saved
observations without a simulator or network:

```sh
PYTHONPATH=source python3 -B source/tools/package_review_followup.py audit . --output /path/to/new-audit.json
```

The output must be new and outside the packet. The audit hashes the complete
inventory, checks all 110 software-module results (1,554 cases, no failures,
errors or skips), independently decodes both 13-case controller pin captures,
compares traces and checks detached SPI/UART guards. It preserves the initial
failing broad run. Forty-five simulator or fixture modules were explicitly
excluded from the generic software command; this is not all possible testing.

`capture-source/` contains the exact source files recorded by the original
review; `source/` contains selected files from the package commit. Only
documentation may differ between those sets. Use the separate exact-commit
Git bundle for the full source tree and history. `MANIFEST.json` hashes all
members; these are integrity checks, not an independent attestation.

For fresh execution follow `source/docs/release-regression.md` in that full
checkout. The packet retains pinned Linux inputs/licenses, selected legacy
Pico/FPGA build fixtures and compiler/SDK identities. Those board profiles
support historical software tests and are not the ASIC hardware baseline.
Rebuildable caches, duplicated historical fixture trees and private review
correspondence are explicitly excluded. Required older fixture archives and
the Linux aarch64 Unix MicroPython executable remain in their identified
earlier review releases. No dependency rebuild is claimed here.

The Unix MicroPython 128 KiB run had 35,584 bytes free after collection: one
checkpoint, not peak usage or available physical-board RAM. It uses a
board-shaped facade and functional RTL, without SDF delays or an installed
board SDK, USB, physical pads, thermal or silicon measurements. Old executions
retain their original source identities and do not qualify changed software.
"""


def package(root, evidence_root, capture_source, commit_arg, output):
    commit = git(root, "rev-parse", "--verify", commit_arg + "^{commit}").decode().strip()
    require(not output.exists() and output.suffix == ".zip", "Use a new ZIP path")
    result = load(regular(root, RESULT))
    closure = check_capture(result, evidence_root, capture_source)
    outcomes = check_outcomes(result, evidence_root)
    broad = load(evidence_root / EVIDENCE / "broad-02/report.json")
    selected = set(result["source_sha256"]) | set(closure) | set(READING)
    selected.update(row["path"] for row in broad["modules"])
    tested = dict(closure)
    tested.update({name: digest for name, digest in result["source_sha256"].items() if not name.startswith("docs/")})
    tested.update({row["path"]: row["sha256"] for row in broad["modules"]})
    files, source_hashes, doc_changes = {}, {}, {}

    def add(name, value, origin, mode=0o644):
        safe_name(name)
        require(name not in files, "Duplicate packet member")
        files[name] = value, origin, mode

    for name in sorted(selected):
        data = git(root, "show", commit + ":" + safe_name(name))
        require(regular(root, name).read_bytes() == data, "Source differs from commit: " + name)
        digest = hashlib.sha256(data).hexdigest()
        require(name not in tested or digest == tested[name], "Tested source differs: " + name)
        if name in RTL:
            require(git(root, "show", BASELINE + ":" + name) == data, "Frozen RTL differs")
        source_hashes[name] = digest
        add("source/" + name, data, "commit:" + commit + ":" + name)
        old = result["source_sha256"].get(name)
        if old and old != digest:
            require(name.startswith("docs/"), "Non-documentation change after testing")
            doc_changes[name] = {"capture_sha256": old, "package_sha256": digest}
    for name in result["source_sha256"]:
        add("capture-source/" + name, regular(capture_source, name), "original capture:" + name)
    payload, excluded = corpus_files(evidence_root)
    for name, _ in references(result):
        require(name in payload, "Required receipt omitted: " + name)
    for name, path in payload.items():
        add("evidence/" + name, path, "saved:" + name)
    identity = {"schema": "buscraft-review-followup-v1", "source_commit": commit,
                "source_tree": git(root, "rev-parse", commit + "^{tree}").decode().strip(),
                "frozen_hardware_baseline": BASELINE, "source_sha256": source_hashes,
                "capture_record_sha256": sha(root / RESULT), "capture_metadata_is_historical": True,
                "document_changes_since_capture": doc_changes,
                "excluded_generated_or_private_files": excluded,
                "verification_summary": {"software_cases": 1554, "runtime_runs": 2, "runtime_cases_each": 13},
                "limits": result["limits"][:-1]}
    add("SOURCE.json", encode(identity), "package identity")
    add("README.md", readme(commit).encode(), "package instructions")
    manifest = {"schema": "buscraft-review-followup-files-v1", "files": {}}
    for name, (value, origin, mode) in sorted(files.items()):
        manifest["files"][name] = {"bytes": value.stat().st_size if isinstance(value, Path) else len(value),
                                  "sha256": sha(value) if isinstance(value, Path) else hashlib.sha256(value).hexdigest(),
                                  "mode": mode, "origin": origin}
    add("MANIFEST.json", encode(manifest), "manifest")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, (value, _, mode) in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2026, 10, 18, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            if isinstance(value, Path):
                with value.open("rb") as src, archive.open(info, "w") as dst:
                    for block in iter(lambda: src.read(1024 * 1024), b""):
                        dst.write(block)
            else:
                archive.writestr(info, value)
    return dict(verify(output), source_commit=commit, frozen_hardware_baseline=BASELINE,
                outcomes=outcomes)


def audit_packet(folder):
    manifest = load(regular(folder, "MANIFEST.json"))
    require(manifest["schema"] == "buscraft-review-followup-files-v1", "Wrong packet schema")
    actual = set()
    for path in folder.rglob("*"):
        require(not path.is_symlink(), "Linked extracted member")
        if path.is_dir():
            continue
        require(path.is_file(), "Nonregular extracted member")
        actual.add(path.relative_to(folder).as_posix())
    require(actual == set(manifest["files"]) | {"MANIFEST.json"}, "Extracted inventory differs")
    for name, item in manifest["files"].items():
        path = regular(folder, name)
        require(path.stat().st_size == item["bytes"] and sha(path) == item["sha256"], "Extracted bytes differ")
        require(path.stat().st_mode & 0o777 == item["mode"], "Extracted mode differs")
    identity = load(regular(folder, "SOURCE.json"))
    require(identity["schema"] == "buscraft-review-followup-v1" and
            identity["frozen_hardware_baseline"] == BASELINE, "Packet identity differs")
    checked_map(folder / "source", identity["source_sha256"])
    require(sha(regular(folder / "source", RESULT)) == identity["capture_record_sha256"], "Capture record differs")
    result = load(folder / "source" / RESULT)
    closure = check_capture(result, folder / "evidence", folder / "capture-source")
    for name, digest in dict(result["source_sha256"], **closure).items():
        if not name.startswith("docs/"):
            require(identity["source_sha256"][name] == digest, "Packaged execution source differs")
    report = load(folder / "evidence" / EVIDENCE / "broad-02/report.json")
    require(all(identity["source_sha256"].get(row["path"]) == row["sha256"]
                for row in report["modules"]), "Packaged regression source differs")
    doc_changes = {name: {"capture_sha256": digest, "package_sha256": identity["source_sha256"][name]}
                   for name, digest in result["source_sha256"].items()
                   if name.startswith("docs/") and identity["source_sha256"][name] != digest}
    require(doc_changes == identity["document_changes_since_capture"], "Documentation change record differs")
    require(identity["verification_summary"] ==
            {"software_cases": 1554, "runtime_runs": 2, "runtime_cases_each": 13}, "Verification summary differs")
    return {"passed": True, "source_commit": identity["source_commit"], "files_verified": len(actual),
            "outcomes": check_outcomes(result, folder / "evidence"),
            "limits": "Saved-observation audit; no fresh execution or physical qualification."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    build = actions.add_parser("build")
    build.add_argument("--source-commit", required=True)
    build.add_argument("--evidence-root", type=Path, default=ROOT)
    build.add_argument("--capture-source", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    check = actions.add_parser("verify")
    check.add_argument("archive", type=Path)
    audit = actions.add_parser("audit")
    audit.add_argument("folder", type=Path)
    audit.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "build":
        report = package(ROOT, args.evidence_root.resolve(), args.capture_source.resolve(),
                         args.source_commit, args.output.resolve())
    elif args.action == "verify":
        report = verify(args.archive.resolve())
    else:
        folder, output = args.folder.resolve(), args.output.resolve()
        require(not output.exists() and folder not in output.parents and output != folder,
                "Use a new output path outside the extracted packet")
        report = audit_packet(folder)
        with output.open("x") as stream:
            stream.write(encode(report).decode())
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
