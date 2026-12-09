#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit sensor-aware rows and unchanged acquisition without rewriting old verdicts."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.max31855_linux import audit as old
from experiments.max31855_repair import audit as scale
from experiments.max31855_fault_display.build import sha, specialize, MAIN, HELPER, HEADER
from experiments.max31855_fault_display.controls import PLAN_SHA, READ_PLAN_SHA, expected_controls

BASE_BINARIES = {
    "Image": "9b323796f5300a3978520c34f07652392626852a02d1f07488005dbe7233ae86",
    "config": "a50d0ada971026ba2eba3a3ac38766e314ad477530a461da9d9d37ce3317f507",
    "guest": "34ecc971efb8ead9ac3896b5aa9f18acee244147066bbf79786e0dfeccab282c",
    "iio_generic_buffer": "005a430d0577a197db6ab6b344ab53c7d7b679a15bd30cab241f624d2e6872e6",
    "kernel_fixture.ko": "ca7605c1562b7637a2868479387d75f1a5e4ff132052c9e150d63cba10e4fa58",
}
SCALE_OBSERVER = "4917f33677ae02bbb3c723adb7f222e7b7d218c7701c6371812655e452c2b618"


def plan():
    path = ROOT / "experiments/max31855_fault_display/plan.json"
    if sha(path) != PLAN_SHA:
        raise ValueError("acceptance plan differs")
    return old.read(path)


def audit_controls(report, binary_sha):
    checks = old.Checks()
    check = checks.check
    expected = expected_controls()
    check(report.get("schema") == "max31855-fault-display-controls-v1" and report.get("error_abi") == "linux" and
          report.get("plan_sha256") == PLAN_SHA and report.get("read_plan_sha256") == READ_PLAN_SHA and report.get("binary_sha256") == binary_sha and
          report.get("runner_sha256") == sha(ROOT / "experiments/max31855_fault_display/controls.py"), "control_identity")
    records = report.get("cases", [])
    check([r.get("name") for r in records] == [e[0] for e in expected], "control_matrix")
    for record, (name, arguments, stdout) in zip(records, expected):
        check(record.get("arguments") == arguments and record.get("stdout") == stdout and
              record.get("returncode") == 0 and record.get("stderr") == "", "control_observation", case=name)
    return checks.result(case_count=len(records))


def audit_console(before, after, profile):
    checks = old.Checks()
    check = checks.check
    prior = old.audit_console(before, profile)
    check(prior["passed"], "scale_only_before_console", details=prior["errors"])
    result = old.audit_console(after, profile)
    # The original observer's acquisition checks remain applicable. Its generic
    # Decimal parser is intentionally inapplicable to the new labelled rows;
    # require exactly those expected parser errors, then independently compare
    # every new row against the separately frozen literal acceptance plan.
    excluded = {"generic_unexpected_output", "generic_values"}
    other = [e for e in result["errors"] if e["code"] not in excluded]
    check(not other, "unchanged_acquisition_console", details=other)
    check([e["code"] for e in result["errors"]].count("generic_unexpected_output") == 3 and
          [e["code"] for e in result["errors"]].count("generic_values") == 1, "specialized_observer_scope")
    text = after.replace("\r", "")
    rows = re.findall(r"^MX_DISPLAY .*?$", text, re.M)
    expected = plan()["actual_linux_profiles"][profile]
    check(rows == [expected] * 3, "fault_display_rows", expected=expected, observed=rows)
    pattern = r"^MX_(?:DIRECT|RAW|RESPONSE|META|STATE) .*?$"
    check(re.findall(pattern, before.replace("\r", ""), re.M) == re.findall(pattern, text, re.M), "same_acquisition")
    return checks.result(profile=profile, display_rows=rows, raw_scans=3, spi_reads=8,
                         labelled_fault_rows=3 if profile in ("open", "short_ground", "short_supply") else 0)


def audit(before, after, utility, controls, observations_only=False):
    before, after, utility = map(Path, (before, after, utility))
    checks, cases = old.Checks(), []
    check = checks.check
    try:
        check(sha(scale.__file__) == SCALE_OBSERVER, "scale_observer_identity")
        check(sha(old.__file__) == scale.OLD_AUDITOR, "original_observer_identity")
        check(sha(before / "source/experiments/max31855/audit.py") == scale.PIN_AUDITOR, "pin_observer_identity")
        # The pinned old observer verifies public-pin provenance; no unverified
        # captured Python is executed before these prerequisites pass.
        manifest = old.read(after / "source-manifest.json")
        scale.check_manifest(after / "source", manifest, check, "source_hash")
        before_sources = old.read(before / "source-manifest.json")
        scale.check_manifest(before / "source", before_sources, check, "before_source_hash")
        for name, digest in before_sources.items():
            if name != "NOTICE":  # Shared notice was updated when the scale repair was committed.
                check(manifest.get(name) == digest, "prior_source_preserved", path=name)
        for path in (ROOT / "experiments/max31855_fault_display").iterdir():
            if path.is_file():
                name = str(path.relative_to(ROOT))
                check(manifest.get(name) == sha(path), "fault_display_source_identity", path=name)
        check(manifest.get("experiments/max31855_fault_display/plan.json") == PLAN_SHA, "frozen_plan")
        for name, digest in old.RTL.items():
            check(manifest.get(name) == digest, "frozen_rtl", path=name)
        check(manifest.get("experiments/linux_integration/provenance.py") == scale.CPIO_READER and
              sha(ROOT / "experiments/linux_integration/provenance.py") == scale.CPIO_READER, "cpio_reader")
        report = old.read(after / "report.json")
        check(report.get("schema") == "max31855-fault-display-execution-v1" and
              report.get("status") == "executed; requires independent fault-display audit" and
              report.get("source_unchanged") is True and report.get("baseline") == old.BASELINE and
              report.get("original_plan_sha256") == old.PLAN and report.get("acceptance_plan_sha256") == PLAN_SHA and
              report.get("read_plan_sha256") == READ_PLAN_SHA and
              report.get("before_report_sha256") == sha(before / "report.json") and
              report.get("application") == "iio_max31855_fault_buffer" and
              report.get("installed_guest_alias") == "/iio_generic_buffer", "execution_identity")
        check(sha(after / "original-kernel-build.json") == sha(before / "original-kernel-build.json"), "same_kernel_receipt")
        kernel = old.read(after / "original-kernel-build.json")
        check(kernel["revision"] == old.REVISION and kernel["archive_sha256"] == old.ARCHIVE, "kernel_revision")
        for name, digest in old.UPSTREAM.items():
            check(sha(after / "upstream-original" / name) == digest, "pinned_driver_and_upstream", path=name)
        build = old.read(utility / "build.json")
        check(report.get("repair_build_sha256") == sha(utility / "build.json") and
              build.get("schema") == "max31855-fault-display-build-v1" and
              build.get("original_main_sha256") == MAIN and build.get("repaired_helper_sha256") == HELPER, "build_binding")
        scale.check_manifest(utility, build["source_hashes"], check, "utility_source_hash")
        for name, digest in (("iio_utils.c", HELPER), ("iio_utils.h", HEADER)):
            check(sha(utility / "source" / name) == digest, "unchanged_repaired_helper", path=name)
        expected_source = specialize((after / "upstream-original/tools/iio/iio_generic_buffer.c").read_text()).encode()
        check((utility / "source/iio_max31855_fault_buffer.c").read_bytes() == expected_source and
              sha(utility / "source/iio_max31855_fault_buffer.c") == build["specialized_main_sha256"], "specialized_derivation")
        for name in ("fault_display.h", "control_probe.c"):
            check(sha(utility / "source" / name) == sha(ROOT / "experiments/max31855_fault_display" / name), "compiled_fault_source", path=name)
        control_result = audit_controls(old.read(controls), build["binaries"]["control_probe"])
        check(control_result["passed"], "compiled_controls", details=control_result["errors"])
        prior_bins, bins = old.read(before / "binary-manifest.json"), old.read(after / "binary-manifest.json")
        check(prior_bins == BASE_BINARIES, "qualified_scale_only_binaries")
        old.check_binary_files(before, prior_bins, observations_only, check)
        old.check_binary_files(after, bins, observations_only, check)
        check(all(bins[n] == prior_bins[n] for n in bins if n != "iio_generic_buffer"), "unchanged_acquisition_binaries")
        check(bins["iio_generic_buffer"] == build["binaries"]["iio_max31855_fault_buffer"] and
              bins["iio_generic_buffer"] != prior_bins["iio_generic_buffer"], "explicit_specialized_alias")
        if not observations_only:
            for name, digest in build["binaries"].items():
                check(sha(utility / name) == digest, "compiled_binary", path=name)
        profiles = report["cases"]
        check(len(profiles) == 8 and {p["profile"] for p in profiles} == set(old.PROFILES), "eight_linux_profiles")
        if checks.errors:
            return checks.result(cases=[], scope="prerequisites failed")
        pin = old.load_pin_auditor(before / "source")
        for case in profiles:
            profile = case["profile"]
            folder = after / profile
            execution = old.read(folder / "execution.json")
            check(sha(folder / "execution.json") == case["execution_sha256"] and case["transfers"] == 8 and
                  execution["error"] is None and execution["qemu_exit"] == 0 and execution["profile"]["name"] == profile and
                  execution["profile"]["raw_word"] == old.PROFILES[profile][0], "case_execution", profile=profile)
            for key, name in (("kernel_sha256", "Image"), ("fixture_sha256", "kernel_fixture.ko"),
                              ("guest_sha256", "guest"), ("utility_sha256", "iio_generic_buffer")):
                check(execution[key] == bins[name], "case_binary_binding", profile=profile, binary=name)
            if not observations_only:
                check(sha(folder / "initramfs.cpio.gz") == execution["initramfs_sha256"], "initramfs_hash", profile=profile)
                scale.check_boot_payload(gzip.decompress((folder / "initramfs.cpio.gz").read_bytes()), bins, check)
            else:
                check(re.fullmatch(r"[0-9a-f]{64}", execution["initramfs_sha256"]) is not None, "recorded_initramfs_hash")
            console = audit_console((before / profile / "console.log").read_text(), (folder / "console.log").read_text(), profile)
            wire = old.audit_wire(folder, profile, pin)
            check(console["passed"], "sensor_aware_console", profile=profile, details=console["errors"])
            check(wire["passed"], "wire_observations", profile=profile, details=wire["errors"])
            check(execution["bridge_proof"] == old.read(folder / "wire/bridge-proof.json"), "bridge_receipt", profile=profile)
            check((folder / "transfers.json").read_bytes() == (before / profile / "transfers.json").read_bytes(), "same_wire_replies", profile=profile)
            cases.append(dict(profile=profile, console=console, wire=wire,
                              before_console_sha256=sha(before / profile / "console.log"), after_console_sha256=sha(folder / "console.log")))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        check(False, "input_error", detail=str(error))
    return checks.result(cases=cases, profile_count=len(cases), display_rows=3 * len(cases),
                         fault_labels_added=9 if len(cases) == 8 else 0,
                         controls=control_result if "control_result" in locals() else None,
                         binary_bytes_verified=not observations_only,
                         scope="Opt-in specialized MAX31855 display; original and scale-only generic examples unchanged",
                         limits=["Combined/malformed/extreme frames are compiled controls, not extra Linux boots",
                                 "Both numeric temperatures suppressed on faults as conservative policy; no independent cold-junction validity claim",
                                 "Constant artificial frames; no analog, SDF, board or silicon results",
                                 "Observation replay excludes executable/initramfs bytes" if observations_only else "Local executable/initramfs bytes verified"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "utility", "controls", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--observations-only", action="store_true")
    args = parser.parse_args()
    result = audit(args.before, args.after, args.utility, args.controls, args.observations_only)
    result["auditor_sha256"] = sha(__file__)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps(dict(passed=result["passed"], checks=result["checks"], errors=result["errors"])))
    raise SystemExit(not result["passed"])
