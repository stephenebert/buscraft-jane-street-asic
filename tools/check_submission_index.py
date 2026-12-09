#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the submission index's retained identities without running experiments.

Only the Python standard library is required. The baseline release ZIP is an
optional external input; no build directory, Git history, simulator, container,
network access, or extracted evidence is needed to check the tracked index.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile

try:
    from tools.retained_source_versions import artifact_source_path
except ModuleNotFoundError:
    from retained_source_versions import artifact_source_path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
BASELINE_ARCHIVE = {
    "filename": "protocol-emulator-flex-v3-39baefd6d366.zip",
    "bytes": 80395674,
    "sha256": "d7e6675fb0837b4dd650025b5cd2ba1ab12f6e312deb533230bb3ace84021d85",
    "availability": "optional_external",
}
RELEASES = {
    "spi-original": "1344345a4bc08b3b7bd05571d2e3127c7087167e",
    "spi-routed": "5ddc81bdd99cef4742cd9cc3cd21c2de7a9b293d",
    "pulse-original": "78f55fa9443741f34105766d1ee26a02d9eefed4",
    "pulse-reusable": "933b4ea1f882a7b7af075823f12a02dac03181dc",
}
RTL = {
    "src/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "src/flex_loader.v": "0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325",
    "src/flex_top.v": "6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46",
}
CLEAN_DEPENDENCY = "c23ef8aecb6926b8cb5cf50fa44df7f374e9a855"
CLEAN_RECIPE = "e33eb3da00f7c28ad5b237d333f464c6a1647e96"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value, "duplicate JSON key: " + key)
        value[key] = item
    return value


def read_json(path):
    return json.loads(path.read_text(), object_pairs_hook=unique_object)


def relative(name):
    require(isinstance(name, str) and name and "\\" not in name and "\x00" not in name,
            "invalid relative path: " + repr(name))
    path = PurePosixPath(name)
    require(not path.is_absolute() and ".." not in path.parts and
            path != PurePosixPath(".") and str(path) == name,
            "unsafe relative path: " + name)
    return path


def file_at(root, name):
    parts = relative(name).parts
    path = root
    for part in parts:
        path = path / part
        require(not path.is_symlink(), "symlink is not an indexed file: " + name)
    require(path.is_file(), "missing indexed file: " + name)
    require(path.resolve().is_relative_to(root), "path escapes root: " + name)
    return path


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def check_identity(path, identity, label):
    require(type(identity["bytes"]) is int and identity["bytes"] >= 0,
            "invalid byte count: " + label)
    require(re.fullmatch(r"[0-9a-f]{64}", identity["sha256"]) is not None,
            "invalid SHA-256: " + label)
    require(path.stat().st_size == identity["bytes"], "byte count differs: " + label)
    require(digest(path) == identity["sha256"], "SHA-256 differs: " + label)


def check_sources(archive, source):
    """Bind the retained source record and snapshots without extracting files."""
    relative(source["record_member"])
    relative(source["snapshot_prefix"])
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        require(len({m.name for m in members}) == len(members), "duplicate archive member")
        for member in members:
            relative(member.name)
            require(member.isfile(), "non-file archive member: " + member.name)
        member = bundle.getmember(source["record_member"])
        data = bundle.extractfile(member).read()
        require(len(data) == source["record_bytes"] and
                hashlib.sha256(data).hexdigest() == source["record_sha256"],
                "retained source record differs: " + source["record_member"])
        record = json.loads(data, object_pairs_hook=unique_object)
        files = record[source["record_key"]] if source["record_key"] else record
        require(len(files) == source["file_count"], "retained source count differs")
        for name, identity in files.items():
            relative(name)
            want = identity["sha256"] if isinstance(identity, dict) else identity
            retained = source["snapshot_prefix"] + "/" + name
            raw = bundle.extractfile(retained).read()
            require(hashlib.sha256(raw).hexdigest() == want,
                    "retained source differs: " + retained)
    return len(files)


def check_clean_rehearsal(root, record, artifact):
    """Check the separate fresh-run receipt graph, without executing auditors."""
    require(record["scope"] == "fresh_dependency_build_and_recipe_execution",
            "clean rehearsal scope differs")
    require(record["baseline_ref"] == "baseline" and record["recipe_ref"] == "pulse-reusable",
            "clean rehearsal historical references differ")
    require(record["dependency_source_commit"] == CLEAN_DEPENDENCY and
            record["execution_source_commit"] == CLEAN_RECIPE,
            "clean rehearsal source identities differ")
    for doc in record["documentation"]:
        file_at(root, doc)

    def retained(role, summary_schema, receipt_schema):
        item = record[role]
        summary_id, archive_id = artifact(item["summary"]), artifact(item["archive"])
        restoration = item["restoration"]
        require(restoration["scope"] == "reaudit_without_execution" and
                restoration["arguments"] == ["verify", "--summary", summary_id["path"]],
                "clean restoration scope/arguments differ: " + role)
        receipt_id = artifact(restoration["receipt"])
        require(artifact(restoration["verifier"])["path"].endswith(".py"),
                "invalid clean restoration entry point: " + role)
        summary, receipt = read_json(root / summary_id["path"]), read_json(root / receipt_id["path"])
        require(summary["schema"] == summary_schema and receipt["schema"] == receipt_schema,
                "clean evidence schema differs: " + role)
        evidence = summary["evidence"]
        require(evidence["archive"] == Path(archive_id["path"]).name and
                evidence["sha256"] == archive_id["sha256"] and evidence["bytes"] == archive_id["bytes"],
                "clean summary/archive binding differs: " + role)
        require(receipt["summary_sha256"] == summary_id["sha256"] and
                receipt["archive_sha256"] == archive_id["sha256"] and
                receipt["verified_files"] == evidence["files"], "clean restoration binding differs: " + role)
        require(receipt["status"] == "passed" and receipt["simulation_rerun"] is False and
                receipt["omitted_binaries_rechecked" if role == "setup" else "omitted_boot_binaries_rechecked"] is False,
                "clean restoration overclaims its scope: " + role)
        return summary, receipt, root / archive_id["path"]

    setup, setup_receipt, _ = retained("setup", "short-pulse-clean-setup-evidence-v1",
                                        "short-pulse-clean-setup-restoration-v1")
    pulse, pulse_receipt, pulse_archive = retained("pulse", "short-pulse-reusable-supplement-v1",
                                                   "short-pulse-recipe-restoration-v1")
    binding, audit, controls = setup["binding"], pulse["report"], pulse["controls"]
    require(binding == setup_receipt["binding"] and binding["schema"] == "short-pulse-clean-setup-binding-v1"
            and binding["status"] == "verified", "clean setup binding differs from restoration")
    require(setup_receipt["legacy_observations_reaudited"] is False and
            setup_receipt["recipe_wire_observations_reaudited"] is False,
            "setup restoration overclaims observation audit")
    require(binding["dependency_commit"] == CLEAN_DEPENDENCY and
            binding["recipe_commit"] == audit["source_parent_commit"] == CLEAN_RECIPE,
            "clean setup/pulse source binding differs")
    require(binding["runtime_image"] == audit["runtime_image"] and
            re.fullmatch(r"sha256:[0-9a-f]{64}", binding["runtime_image"]) is not None,
            "clean setup/pulse runtime binding differs")
    require(binding["recipe_audit_sha256"] == pulse["evidence"]["audit_sha256"] and
            binding["recipe_source_manifest_sha256"] == audit["source_manifest_sha256"],
            "clean setup/pulse evidence binding differs")
    require(binding["fresh_dependency_phase_count"] == 25 and binding["recipe_exit_code"] == 2 and
            binding["uart_pairs_reported"] == 3, "clean setup coverage/verdict differs")
    require(audit["schema"] == "short-pulse-reusable-audit-v1" and audit["status"] == "qualified" and
            not audit["qualification_failures"] and audit["hardware_profile"] == "flex-v3" and
            audit["engine"] == 1 and audit["qualified_cases"] == audit["uart_comparisons"] == 3 and
            audit["predeclared_cases"] == 2 and audit["observed_only_cases"] == 1 and
            audit["observation_reaudit_only"] is False and audit["omitted_boot_binaries_rechecked"] is True,
            "clean pulse full execution qualification differs")
    mismatch = [{"case": "complete_fix-required-1500us", "field": "notifications", "predicted": 1, "observed": 0}]
    require(audit["prediction_comparison"] == "discrepancies" and audit["prediction_discrepancies"] == mismatch,
            "clean pulse expected mismatch was changed or hidden")
    expected = {
        ("complete_fix", "required-1500us"): (1500, 10, "mismatch", 0),
        ("complete_fix", "required-1800us"): (1800, 10, "matched", 1),
        ("old", "observe-late-1800us"): (1800, 1300, "observed_only", None),
    }
    cases = {(case["variant"], case["case_id"]): case for case in audit["cases"]}
    require(len(audit["cases"]) == len(cases) == 3 and set(cases) == set(expected),
            "clean pulse case identities differ")
    for key, (width, delay, outcome, notifications) in expected.items():
        case = cases[key]
        observed = case["observed"]["notifications"]
        require(type(observed) is int and observed >= 0 and
                (notifications is None or observed == notifications),
                "clean pulse notification count differs: " + key[1])
        require(case["qualification"] == case["uart"]["status"] == "passed" and
                case["uart"]["complete_frames"] > 0 and case["actual_pulse_width_ps"] == width * 1000000 and
                case["delay_us"] == delay and case["expectation_outcome"] == outcome,
                "clean pulse case outcome differs: " + key[1])
        require(case["prediction_mode"] == ("observed_only" if key[0] == "old" else "predeclared") and
                case["predicted"] == ({} if key[0] == "old" else {"notifications": 1}) and
                case["discrepancies"] == ([{"field": "notifications", "predicted": 1, "observed": 0}]
                                           if width == 1500 else []),
                "clean pulse requirement policy differs: " + key[1])
    outcomes = [dict(driver=key[0], case=key[1], outcome=expected[key][2],
                     notifications=cases[key]["observed"]["notifications"])
                for key in sorted(expected)]
    require(binding["recipe_outcomes"] == outcomes, "clean setup outcome summary differs")
    require(controls["status"] == "passed" and controls["baseline_recipe_sha256"] == audit["recipe_sha256"] and
            controls["rejected_count"] == len(controls["negative_controls"]) > 0 and
            all(item["rejected"] is True for item in controls["negative_controls"]) and
            controls["positive_controls"] and all(item["passed"] is True for item in controls["positive_controls"]),
            "clean pulse evidence controls differ")
    preservation = pulse["baseline_preservation"]
    require(preservation["status"] == "passed" and preservation["baseline_commit"] == BASELINE and
            preservation["rtl_matches_baseline_commit"] is True and
            all(preservation["sha256"][name] == value for name, value in RTL.items()),
            "clean pulse baseline preservation differs")
    require(pulse_receipt["linux_wire_cases_reaudited"] == pulse_receipt["uart_pairs_reaudited"] == 3 and
            pulse_receipt["requirement_outcome_preserved"] == "discrepancies",
            "clean pulse restoration coverage/verdict differs")
    snapshot = record["pulse"]["source_snapshot"]
    require(snapshot["record_member"] == "matrix/source-manifest.json" and snapshot["record_key"] is None and
            snapshot["snapshot_prefix"] == "matrix/sources" and
            snapshot["record_sha256"] == audit["source_manifest_sha256"],
            "clean pulse retained source binding differs")
    source_count = check_sources(pulse_archive, snapshot)
    require(source_count == pulse_receipt["source_files_verified"], "clean pulse restored source count differs")
    return source_count


def verify(root, manifest, baseline_archive=None):
    require(manifest["schema"] == "submission-evidence-index-v1", "unsupported index schema")
    baseline = manifest["baseline"]
    require(baseline["source_commit"] == BASELINE, "baseline source identity differs")
    require(baseline["archive"] == BASELINE_ARCHIVE, "baseline archive identity differs")
    require(baseline["scope"] == "historical_engineering_release", "baseline scope differs")
    require(manifest["check_scope"] == "integrity_only_no_execution", "check scope differs")

    artifacts = manifest["artifacts"]
    require(isinstance(artifacts, dict) and artifacts, "empty artifact inventory")
    paths = set()
    for key, item in artifacts.items():
        artifact_source_path(item)
        require(item["path"] not in paths, "duplicate artifact path: " + item["path"])
        paths.add(item["path"])
        check_identity(file_at(root, item["path"]), item, key)

    used = set()

    def artifact(key):
        require(key in artifacts, "unknown artifact reference: " + str(key))
        used.add(key)
        return artifacts[key]

    require(len(baseline["rtl"]) == 3, "baseline must bind three RTL files")
    bound_rtl = {artifact_source_path(artifact(key)): artifact(key)["sha256"] for key in baseline["rtl"]}
    require(bound_rtl == RTL, "retained RTL differs from fixed baseline identities")
    records = manifest["records"]
    require(set(records) == set(RELEASES), "historical record inventory differs")
    source_count = 0
    for key, record in records.items():
        require(record["release_commit"] == RELEASES[key], "release identity differs: " + key)
        require(record["scope"] == "retained_execution", "historical scope differs: " + key)
        require(record["baseline_ref"] == "baseline", "unknown baseline reference: " + key)
        require(record["restoration"]["scope"] == "reaudit_without_execution",
                "restoration scope differs: " + key)
        require(record["restoration"]["arguments"] == (["verify"] if key.startswith("pulse-") else []),
                "restoration arguments differ: " + key)
        summary_id = artifact(record["summary"])
        archive_id = artifact(record["archive"])
        receipt_id = artifact(record["restoration"]["receipt"])
        verifier_id = artifact(record["restoration"]["verifier"])
        require(verifier_id["path"].endswith(".py"), "invalid restoration entry point")
        for source_id in record["source_entrypoints"]:
            artifact(source_id)
        summary = read_json(root / summary_id["path"])
        receipt = read_json(root / receipt_id["path"])
        evidence = summary["evidence"]
        require(evidence["archive"] == Path(archive_id["path"]).name and
                evidence["sha256"] == archive_id["sha256"] and
                evidence["bytes"] == archive_id["bytes"], "summary/archive binding differs: " + key)
        require(receipt["summary_sha256"] == summary_id["sha256"] and
                receipt.get("archive_sha256", receipt.get("evidence_sha256")) == archive_id["sha256"],
                "restoration binding differs: " + key)
        require(receipt["status"] == "passed" and receipt["simulation_rerun"] is False,
                "restoration is not an execution receipt: " + key)
        summary_baseline = summary.get("baseline_commit", summary.get("baseline_preservation", {}).get("baseline_commit"))
        require(summary_baseline == BASELINE, "summary baseline differs: " + key)
        for doc in record["documentation"]:
            file_at(root, doc)
        source_count += check_sources(root / archive_id["path"], record["source_snapshot"])

    require(records["spi-routed"]["execution_source_commit"] ==
            "b667371f8bf3fc248be1da058fca8c1e2b7ac96b", "routed execution source differs")
    routed = read_json(root / artifact(records["spi-routed"]["summary"])["path"])
    require(routed["execution_source_commit"] == records["spi-routed"]["execution_source_commit"] and
            routed["firmware_commit"] == records["spi-original"]["release_commit"],
            "routed/original source relationship differs")
    pulse = read_json(root / artifact(records["pulse-original"]["summary"])["path"])
    require(records["pulse-original"]["execution_source_parent_commit"] == pulse["source_release_commit"],
            "original pulse execution source differs")
    reusable = read_json(root / artifact(records["pulse-reusable"]["summary"])["path"])
    require(records["pulse-reusable"]["execution_source_parent_commit"] ==
            reusable["report"]["source_parent_commit"] == RELEASES["pulse-original"],
            "reusable pulse source parent differs")
    require(records["spi-routed"]["depends_on"] == ["spi-original"] and
            records["pulse-reusable"]["depends_on"] == ["pulse-original"] and
            records["spi-original"]["depends_on"] == [] and records["pulse-original"]["depends_on"] == [],
            "historical dependency graph differs")
    clean_checked = "clean_rehearsal" in manifest
    if clean_checked:
        source_count += check_clean_rehearsal(root, manifest["clean_rehearsal"], artifact)
    require("hardware_limits" in manifest, "required hardware_limits record missing")
    try:
        from tools.check_hardware_limits_index import check as check_hardware_limits
    except ModuleNotFoundError:
        from check_hardware_limits_index import check as check_hardware_limits
    hardware_limits = check_hardware_limits(root, manifest["hardware_limits"], artifact)
    source_count += hardware_limits["source_files_verified"]
    require("checker_followup" in manifest, "required checker_followup record missing")
    try:
        from tools.check_checker_followup_index import check as check_checker_followup
    except ModuleNotFoundError:
        from check_checker_followup_index import check as check_checker_followup
    checker_followup = check_checker_followup(root, manifest["checker_followup"], artifact)
    source_count += checker_followup["source_files_verified"]
    require("firmware_timeout" in manifest, "required firmware_timeout record missing")
    try:
        from tools.check_firmware_timeout_index import check as check_firmware_timeout
    except ModuleNotFoundError:
        from check_firmware_timeout_index import check as check_firmware_timeout
    firmware_timeout = check_firmware_timeout(root, manifest["firmware_timeout"], artifact)
    source_count += firmware_timeout["source_files_verified"]
    require(used == set(artifacts), "unreferenced artifact in index")

    current = manifest["current_workflow"]
    require(current["scope"] == "instructions_not_execution_evidence", "current workflow scope differs")
    require(current["uses_record"] == "pulse-reusable", "current workflow references unknown evidence")
    require(current["restoration_document"] != current["fresh_execution_document"],
            "restoration and fresh execution documents must be distinct")
    for field in ("index_document", "restoration_document", "fresh_execution_document", "dependency_document"):
        file_at(root, current[field])
    archive_state = "not_supplied_optional_external"
    if baseline_archive is not None:
        require(baseline_archive.name == BASELINE_ARCHIVE["filename"], "baseline ZIP filename differs")
        require(baseline_archive.is_file() and not baseline_archive.is_symlink(), "baseline ZIP missing or symlink")
        check_identity(baseline_archive, BASELINE_ARCHIVE, "external baseline ZIP")
        archive_state = "verified"
    return {
        "schema": "submission-index-check-v1", "status": "passed",
        "scope": "Integrity of indexed files and retained source snapshots; no restoration auditor or simulator executed.",
        "artifacts_verified": len(artifacts), "historical_records": len(records),
        "retained_source_files_verified": source_count, "baseline_archive": archive_state,
        "simulation_rerun": False, "physical_flow_rerun": False,
        "current_hardware_qualified": False,
        "baseline_rtl_locations": {artifact_source_path(artifact(key)): artifact(key)["path"]
                                   for key in baseline["rtl"]},
        "clean_rehearsal_checked": clean_checked,
        "hardware_limits": hardware_limits,
        "checker_followup": checker_followup,
        "firmware_timeout": firmware_timeout,
        "fresh_dependency_execution_performed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root (default: this checkout)")
    parser.add_argument("--manifest", type=Path, help="index JSON (default: ROOT/docs/submission-evidence.json)")
    parser.add_argument("--baseline-archive", type=Path, help="optional exact external baseline release ZIP")
    args = parser.parse_args()
    try:
        root = args.root.resolve()
        result = verify(root, read_json(args.manifest or root / "docs/submission-evidence.json"), args.baseline_archive)
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError) as error:
        result = {"schema": "submission-index-check-v1", "status": "failed", "failure": str(error)}
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
