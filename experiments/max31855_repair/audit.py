#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent repair verdict; original failure remains a required before observation."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.max31855_linux import audit as original
from experiments.max31855_repair.build import PATCHED, UPSTREAM, sha
from experiments.max31855_repair.lookup_controls import CASES, G, S
from experiments.linux_integration.provenance import cpio_files

OLD_AUDITOR = "c4f668fad96fae9f9cbb2613403346858bd4f693e54f443faf92ff1fae74ef86"
PIN_AUDITOR = "ededc6d1471e21c55d598de33725cafd3b58e80e5218992014e57acfb387b59a"
CPIO_READER = "7149517ee7304655bad1631f2f272938ab449cb7b902d52288310bfdeeeb25e4"


def check_manifest(base, manifest, check, code):
    for name, digest in manifest.items():
        path = Path(name)
        safe = not path.is_absolute() and ".." not in path.parts
        target = base / path
        check(safe and target.is_file() and not target.is_symlink() and sha(target) == digest,
              code, path=name)


def check_pair(before_text, after_text, profile):
    checks = original.Checks()
    # Compare recorded acquisition values, not utility rows or kernel timestamps.
    pattern = r"^MX_(?:DIRECT|RAW|RESPONSE|META|STATE) .*?$"
    before = re.findall(pattern, before_text.replace("\r", ""), re.M)
    after = re.findall(pattern, after_text.replace("\r", ""), re.M)
    checks.check(before == after, "before_after_acquisition_differs", profile=profile)
    result = original.audit_console(after_text, profile)
    checks.check(result["passed"], "repaired_console", profile=profile, details=result["errors"])
    return checks.result(console=result)


def check_boot_payload(data, binaries, check):
    packed = cpio_files(data)
    for name in ("iio_generic_buffer", "guest", "kernel_fixture.ko"):
        check(name in packed and hashlib.sha256(packed[name]).hexdigest() == binaries[name],
              "boot_payload_binary", binary=name)


def audit_lookup(report, binary_sha256):
    checks = original.Checks()
    check = checks.check
    check(report.get("schema") == "max31855-repair-lookup-controls-v1" and report.get("error_abi") == "linux" and
          report.get("binary_sha256") == binary_sha256 and
          report.get("runner_sha256") == sha(ROOT / "experiments/max31855_repair/lookup_controls.py"),
          "lookup_identity")
    expected = {(base, name): (files, code, scale) for base in ("/tmp", "/dev/shm")
                for name, files, code, scale in CASES}
    cases = report.get("cases", [])
    check(len(cases) == len(expected) and {(c["filesystem"], c["name"]) for c in cases} == set(expected),
          "lookup_case_matrix")
    orders = set()
    for case in cases:
        key = (case["filesystem"], case["name"])
        if key not in expected:
            continue
        files, code, scale = expected[key]
        observed = case["observed"]
        check(case["files"] == [list(item) for item in files] and case["returncode"] == 0 and
              observed["return_code"] == code and observed["scale"] == scale and
              observed["raw320_millidegrees"] == 320 * scale and
              observed["before"] == observed["after"] and
              sorted(observed["before"]) == sorted([".", ".."] + [f[0] for f in files]) and
              json.loads(case["stdout"]) == observed and case["stderr"] == "",
              "lookup_observation", case=key)
        if case["name"] in ("generic_created_first", "specific_created_first"):
            orders.add(tuple(x for x in observed["before"] if x in (G, S)))
    check(orders == {(G, S), (S, G)}, "both_actual_directory_orders")
    return checks.result(case_count=len(cases), actual_matching_orders=[list(x) for x in sorted(orders)])


def audit(before, after, utility, lookup, observations_only=False):
    before, after, utility = map(Path, (before, after, utility))
    checks = original.Checks()
    check, cases = checks.check, []
    try:
        check(sha(original.__file__) == OLD_AUDITOR, "original_observer_identity")
        check(sha(before / "source/experiments/max31855/audit.py") == PIN_AUDITOR,
              "original_pin_observer_identity")
        if checks.errors:
            return checks.result(cases=[])
        baseline = original.audit(before, observations_only)
        expected_failures = {(name, "generic_values") for name in original.PROFILES if name != "zero"}
        check(baseline["execution_integrity"] and not baseline["passed"] and
              {(e.get("profile"), e["code"]) for e in baseline["errors"]} == expected_failures and
              len(baseline["errors"]) == 7, "original_failures_retained", details=baseline["errors"])
        report = original.read(after / "report.json")
        manifest = original.read(after / "source-manifest.json")
        check_manifest(after / "source", manifest, check, "after_source_hash")
        before_sources = original.read(before / "source-manifest.json")
        for name, digest in before_sources.items():
            check(manifest.get(name) == digest, "original_source_unchanged", path=name)
        for name in ("audit.py", "build.py", "run.py", "lookup_controls.py", "iio-utils-specific-first.patch"):
            path = "experiments/max31855_repair/" + name
            check(manifest.get(path) == sha(ROOT / path), "repair_source_identity", path=path)
        check(manifest.get("experiments/linux_integration/provenance.py") == CPIO_READER and
              sha(ROOT / "experiments/linux_integration/provenance.py") == CPIO_READER, "cpio_reader_identity")
        check(report.get("schema") == "max31855-repaired-userspace-execution-v1" and
              report.get("status") == "executed; requires independent repair audit" and
              report.get("source_unchanged") is True and report.get("baseline") == original.BASELINE and
              report.get("original_plan_sha256") == original.PLAN and
              report.get("before_report_sha256") == sha(before / "report.json"), "repair_execution_identity")
        check(sha(after / "original-kernel-build.json") == sha(before / "kernel-build.json"), "original_kernel_receipt")
        for name, digest in original.UPSTREAM.items():
            check(sha(after / "upstream-original" / name) == digest, "unchanged_upstream", path=name)
        build = original.read(utility / "build.json")
        lookup_result = audit_lookup(original.read(lookup), build["binaries"]["scale_lookup_probe"])
        check(lookup_result["passed"], "lookup_controls", details=lookup_result["errors"])
        check(report.get("repair_build_sha256") == sha(utility / "build.json") and
              build.get("schema") == "max31855-userspace-repair-build-v1" and
              build.get("linux_revision") == original.REVISION and
              build.get("original_sources") == UPSTREAM and
              build.get("patched_helper_sha256") == PATCHED and
              build.get("patch_sha256") == sha(ROOT / "experiments/max31855_repair/iio-utils-specific-first.patch"),
              "repair_build_binding")
        check_manifest(utility, build["source_hashes"], check, "repair_source_hash")
        check(sha(utility / "patched/iio_utils.c") == PATCHED, "patched_helper_identity")
        for name in ("iio_generic_buffer.c", "iio_utils.h"):
            check(sha(utility / "patched" / name) == UPSTREAM[name], "unmodified_utility_component", path=name)
        before_bins = original.read(before / "binary-manifest.json")
        after_bins = original.read(after / "binary-manifest.json")
        original.check_binary_files(after, after_bins, observations_only, check)
        check(all(after_bins[n] == before_bins[n] for n in after_bins if n != "iio_generic_buffer"),
              "same_acquisition_binaries")
        check(after_bins["iio_generic_buffer"] == build["binaries"]["iio_generic_buffer"] and
              after_bins["iio_generic_buffer"] != before_bins["iio_generic_buffer"], "repaired_binary_binding")
        if not observations_only:
            for name, digest in build["binaries"].items():
                check(sha(utility / name) == digest, "repair_binary_hash", path=name)
        profiles = report["cases"]
        check(len(profiles) == 8 and {p["profile"] for p in profiles} == set(original.PROFILES), "repair_profile_matrix")
        if checks.errors:
            return checks.result(cases=[], before=baseline, scope="prerequisites failed")
        pin = original.load_pin_auditor(before / "source")
        for case in profiles:
            name = case["profile"]
            folder = after / name
            execution = original.read(folder / "execution.json")
            check(sha(folder / "execution.json") == case["execution_sha256"] and case["transfers"] == 8,
                  "repair_execution_receipt", profile=name)
            check(execution["error"] is None and execution["qemu_exit"] == 0 and
                  execution["profile"]["name"] == name and execution["profile"]["raw_word"] == original.PROFILES[name][0],
                  "repair_execution_status", profile=name)
            for key, filename in (("kernel_sha256", "Image"), ("fixture_sha256", "kernel_fixture.ko"),
                                  ("guest_sha256", "guest"), ("utility_sha256", "iio_generic_buffer")):
                check(execution[key] == after_bins[filename], "repair_case_binary_binding", profile=name, binary=filename)
            if not observations_only:
                check(sha(folder / "initramfs.cpio.gz") == execution["initramfs_sha256"], "repair_initramfs", profile=name)
                check_boot_payload(gzip.decompress((folder / "initramfs.cpio.gz").read_bytes()), after_bins, check)
            else:
                check(re.fullmatch(r"[0-9a-f]{64}", execution["initramfs_sha256"]) is not None, "repair_initramfs_hash_format")
            before_text, after_text = (before / name / "console.log").read_text(), (folder / "console.log").read_text()
            paired = check_pair(before_text, after_text, name)
            wire = original.audit_wire(folder, name, pin)
            check(paired["passed"], "paired_observations", profile=name, details=paired["errors"])
            check(wire["passed"], "repaired_wire", profile=name, details=wire["errors"])
            check(execution["bridge_proof"] == original.read(folder / "wire/bridge-proof.json"), "bridge_receipt_binding", profile=name)
            check((folder / "transfers.json").read_bytes() == (before / name / "transfers.json").read_bytes(),
                  "same_wire_reply_bytes", profile=name)
            cases.append(dict(profile=name, paired=paired, wire=wire,
                              before_console_sha256=sha(before / name / "console.log"),
                              after_console_sha256=sha(folder / "console.log")))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        check(False, "input_error", detail=str(error))
    return checks.result(cases=cases, profile_count=len(cases), repaired_display_rows=3 * len(cases),
                         lookup_controls=lookup_result if "lookup_result" in locals() else None,
                         before_prediction_failures=7, binary_bytes_verified=not observations_only,
                         scope="userspace scale lookup repair; unchanged driver, fixture, guest, firmware and frozen RTL",
                         fault_display_rows_without_indicator=9 if len(cases) == 8 else None,
                         fault_indication_repaired=False,
                         limitations=["No board, silicon, SDF or analog sensor measurement",
                                      "Pinned cached kernel and runtime reused; repaired userspace binary rebuilt",
                                      "Generic display still omits fault indicators; fault bits remain in raw scans",
                                      "Saved-observation replay does not verify excluded executable/initramfs bytes" if observations_only
                                      else "All local executable/initramfs bytes checked; no fresh dependency installation"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "utility", "lookup", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--observations-only", action="store_true")
    args = parser.parse_args()
    result = audit(args.before, args.after, args.utility, args.lookup, args.observations_only)
    result["auditor_sha256"] = sha(__file__)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps(dict(passed=result["passed"], checks=result["checks"], errors=result["errors"])))
    raise SystemExit(not result["passed"])
