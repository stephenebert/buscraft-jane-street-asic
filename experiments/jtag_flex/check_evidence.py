#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore saved JTAG observations and rerun their pin/readback audit.

This verifies retained evidence. It does not execute RTL or manufacture a chip.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.retained_source_versions import compare
# The pre-execution plan is the oracle, independently of each result's pattern.
PLAN_SHA256 = '974c3d20f26d01f5fe8e19b10a6b81536a2145b8db49664b046f1ec7fd31bb38'
NEGATIVE_CONTROLS = {
    'wrong-tdo': 'IDCODE pin bits differ',
    'wrong-tap-path': 'incorrect IR/DR scan sequence or lengths',
    'wrong-sample-pin': 'IDCODE host readback differs',
}
BASELINE_HASHES = {
    "src/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "src/flex_loader.v": "0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325",
    "src/flex_top.v": "6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def safe(name):
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or str(p) != name or not p.parts:
        raise ValueError("unsafe archive path: " + name)
    return p


def check(condition, message):
    if not condition:
        raise ValueError(message)


def expected_cases(plan, record):
    positive = {f'engine-{engine}-pattern-{index}': (engine, pattern, None)
                for engine in (0, 1) for index, pattern in enumerate(plan['cases'])}
    negative = {name: (0, plan['cases'][0], error)
                for name, error in NEGATIVE_CONTROLS.items()}
    for field, expected in (('positive_cases', positive), ('negative_controls', negative)):
        cases = record[field]
        check(len(cases) == len(expected) and {case['name'] for case in cases} == set(expected),
              field+' coverage differs from frozen plan')
        for case in cases:
            engine, pattern, error = expected[case['name']]
            check(case['engine'] == engine and case['pattern'] == pattern,
                  'case pattern/engine differs from frozen plan: '+case['name'])
            check(case.get('required_error') == error, 'control expectation differs: '+case['name'])
    return positive | negative


def replay_audits(folder):
    record = read(folder / "result.json")
    check(record["schema"] == "jtag-flex-result-v1" and record["status"] == "passed", "run did not pass")
    check(sha(folder / "source-manifest.json") == record["source_manifest_sha256"], "source manifest differs")
    manifest = read(folder / "source-manifest.json")
    check(manifest == record["source_sha256"], "source records differ")
    for name, digest in manifest.items():
        safe(name)
        check(sha(folder / "source" / name) == digest, "source differs: " + name)
    for name, digest in BASELINE_HASHES.items():
        check(manifest.get(name) == digest, "baseline RTL differs: " + name)
    plan_path = folder / "source/experiments/jtag_flex/plan.json"
    check(sha(plan_path) == record["plan_sha256"] == PLAN_SHA256, "frozen plan differs")
    check((folder / "source/experiments/jtag_flex/plan.sha256").read_text().strip() == record["plan_sha256"], "plan freeze differs")
    check(len(record["positive_cases"]) == 6 and len(record["negative_controls"]) == 3, "case counts differ")
    expected = expected_cases(read(plan_path), record)
    for name, metadata in record["programs"].items():
        safe(name)
        program = folder / (name + ".hex")
        check(sha(program) == metadata["sha256"], "firmware differs: " + name)
        check(len(program.read_text().splitlines()) == metadata["words"], "firmware length differs")
    check(record["programs"]["jtag"]["words"] == 34, "JTAG capacity result differs")
    check(record["compile"]["returncode"] == 0 and sha(folder / "compile.log") == record["compile"]["log_sha256"], "compile outcome differs")
    for case in record["positive_cases"] + record["negative_controls"]:
        engine, pattern, required_error = expected[case['name']]
        case_folder = folder / safe(case["name"])
        check(case["simulation"]["returncode"] == 0, "simulation failed")
        check(sha(case_folder / "simulation.log") == case["simulation"]["log_sha256"], "simulation log differs")
        check("JTAG_FIXTURE_COMPLETE" in (case_folder / "simulation.log").read_text(), "simulation did not complete")
        check(sha(case_folder / "pins.csv") == case["pins_sha256"], "pin observations differ")
        check(sha(case_folder / "readback.csv") == case["readback_sha256"], "readback differs")
        code = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
                "from experiments.jtag_flex.audit import audit;"
                "print(json.dumps(audit(sys.argv[2],int(sys.argv[3]),int(sys.argv[4],16),int(sys.argv[5],16)),sort_keys=True))")
        result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(folder / "source"), str(case_folder),
                                 str(engine), pattern["idcode"], pattern["bypass_tx"]],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
        check(result.returncode == 0, "auditor failed: " + result.stderr)
        recomputed = json.loads(result.stdout)
        check(recomputed == case["audit"] == read(case_folder / "audit.json"), "recomputed audit differs")
        if required_error is not None:
            check(recomputed["status"] == "failed" and required_error in recomputed["errors"], "negative control no longer detected")
        else:
            check(recomputed["status"] == "passed", "positive case failed")
    return record


def verify(summary_path, output):
    summary = read(summary_path)
    check(summary["schema"] == "jtag-flex-evidence-v1" and summary["status"] == "passed", "invalid summary")
    source_versions = []
    for name, digest in BASELINE_HASHES.items():
        changed = compare(ROOT, name, digest, sha(ROOT/name))
        if changed:
            source_versions.append(changed)
    archive = summary_path.parent / summary["evidence"]["filename"]
    check(sha(archive) == summary["evidence"]["sha256"], "archive digest differs")
    check(archive.stat().st_size == summary["evidence"]["bytes"], "archive size differs")
    restored = output / "restored"
    restored.mkdir()
    names = set()
    with tarfile.open(archive, "r:gz") as handle:
        for member in handle:
            name = str(safe(member.name))
            check(member.isfile() and name not in names, "non-file or duplicate archive member")
            names.add(name)
            target = restored / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(handle.extractfile(member).read())
    inventory = read(restored / "inventory.json")
    check(sha(restored / "inventory.json") == summary["evidence"]["inventory_sha256"], "inventory identity differs")
    check(names == set(inventory) | {"inventory.json"}, "inventory coverage differs")
    for name, metadata in inventory.items():
        target = restored / safe(name)
        check(sha(target) == metadata["sha256"] and target.stat().st_size == metadata["bytes"], "retained file differs: " + name)
    check(len(inventory) == summary["evidence"]["files"], "inventory count differs")
    records = []
    for name in ("primary", "replay"):
        check(sha(restored / name / "result.json") == summary["runs"][name]["result_sha256"], "run result differs")
        records.append(replay_audits(restored / name))
    check(records[0]["source_manifest_sha256"] == records[1]["source_manifest_sha256"], "saved-source repeat differs")
    first = records[0]["positive_cases"] + records[0]["negative_controls"]
    second = records[1]["positive_cases"] + records[1]["negative_controls"]
    check([(c["name"], c["pins_sha256"], c["readback_sha256"], c["audit"]) for c in first] ==
          [(c["name"], c["pins_sha256"], c["readback_sha256"], c["audit"]) for c in second], "saved-source observations differ")
    result = dict(schema="jtag-flex-restoration-v1", status="passed",
                  files_checked=len(inventory), recomputed_audits=18, rtl_executed=False,
                  frozen_plan_sha256=PLAN_SHA256, patterns_bound_to_plan=6,
                  negative_control_expectations=3,
                  current_production_rtl_matches=all(sha(ROOT/n)==h for n,h in BASELINE_HASHES.items()),
                  current_hardware_qualified=False, source_versions=source_versions,
                  archive_sha256=summary["evidence"]["sha256"], source_repeat_identical=True,
                  scope="Restored source/observations, checked hashes and reran the saved pin/readback auditor; no new RTL simulation.")
    (output / "verification.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, default=ROOT / "results/jtag_flex.json")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=False)
        print(json.dumps(verify(args.summary.resolve(), output), sort_keys=True))
    else:
        with tempfile.TemporaryDirectory(prefix="jtag-evidence-") as path:
            print(json.dumps(verify(args.summary.resolve(), Path(path)), sort_keys=True))


if __name__ == "__main__":
    main()
