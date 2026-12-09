#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify a completed MAX31855 feasibility run without rerunning simulation.

The matrix is specified here independently of run.py. Public-pin observations
are checked again by the auditor captured with the run, in isolated Python.
The receipt must be outside the evidence directory; captured files stay intact.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
PLAN = "c9a7a064fb3c51d7b68d8a8bc6503f9261eb97563122855023eb7ca837b8b9d7"
PROFILE_HASH = "b2ef3217f15c350fc6239035417420b0f8e7adf5da32f312946269c17fdd7e05"
RTL = {
    "src/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "src/flex_loader.v": "0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325",
    "src/flex_top.v": "6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46",
}
SOURCE_NAMES = set(RTL) | {
    "LICENSE", "NOTICE", "tools/protocol_program.py", "tools/hardware_profile.py",
    "tools/uart_program.py", "experiments/max31855/plan.md",
    "experiments/max31855/plan.sha256", "experiments/max31855/profiles.json",
    "experiments/max31855/program.py", "experiments/max31855/testbench.v",
    "experiments/max31855/audit.py", "experiments/max31855/run.py",
    "experiments/max31855/README.md", "test/test_max31855_program.py",
    "test/test_max31855_audit.py",
}
# Raw word, signed quarter-degrees, signed sixteenth-degrees, fault, detail.
PROFILES = {
    "room": (0x01941400, 101, 320, 0, 0),
    "negative": (0xFF5C1400, -41, 320, 0, 0),
    "hot": (0x4E205500, 5000, 1360, 0, 0),
    "cold": (0xF060F7F0, -1000, -129, 0, 0),
    "zero": (0, 0, 0, 0, 0),
    "open": (0x01951401, 101, 320, 1, 1),
    "short_ground": (0x01951402, 101, 320, 1, 2),
    "short_supply": (0x01951404, 101, 320, 1, 4),
}
RAW = {name: values[0] for name, values in PROFILES.items()}
RAW.update(alternating_a=0xAAAAAAAA, alternating_5=0x55555555, stall=0xA55AA55A)
MAPS = {0: [5, 0, 7, 2], 1: [1, 4, 3, 6]}
UART_PINS = {0: 1, 1: 7}
CONTROLS = {
    "clear_fault": ("open", "profile", "reply_bits"),
    "wrong_order": ("room", "profile", "reply_bits"),
    "no_cs_checks": ("alternating_a", "abort_control", "release_deadline"),
    "no_watchdog": ("stall", "stall", "watchdog_fault_timing"),
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(name):
    if name not in PROFILES:
        return None
    _, thermocouple, junction, fault, detail = PROFILES[name]
    return dict(thermocouple_quarters=thermocouple,
                cold_junction_sixteenths=junction, fault=fault,
                fault_detail=detail, reserved=0)


def matrix():
    result = {}
    for engine in (0, 1):
        for phase in (1, 13, 27, 49):
            specs = [(name, "profile", 0) for name in PROFILES]
            specs += [(name, "transport", 0) for name in ("alternating_a", "alternating_5")]
            specs += [("stall", "stall", count) for count in (0, 8, 16, 24, 31)]
            for image, suite, edges in specs:
                name = f"e{engine}-p{phase}-{image}-{edges}"
                for alone in (False, True):
                    result[name + ("-isolated" if alone else "")] = dict(
                        image=image, expected_profile=image, engine=engine,
                        phase_ns=phase, suite=suite, stalled_edges=edges, alone=alone)
    for image, (profile, suite, _) in CONTROLS.items():
        result["control-" + image] = dict(image=image, expected_profile=profile,
            engine=0, phase_ns=1, suite=suite, stalled_edges=0, alone=False)
    return result


def case_matrix(suite, edges):
    cases = [("start_selected", "startup_selected", 0)]
    if suite == "transport":
        cases += [("initial_complete", "valid", 32), ("zero_clock_selection", "abort", 0),
                  ("recover_empty", "valid", 32)]
        for index in range(32):
            for side in ("before", "after"):
                cases += [(f"abort_{index}_{side}", "abort", index + (side == "after")),
                          (f"recover_{index}_{side}", "valid", 32)]
        for index in (7, 15, 23, 31):
            for offset in range(1, 13):
                cases += [(f"boundary_{index}_{offset}", "abort", index + 1),
                          (f"recover_boundary_{index}_{offset}", "valid", 32)]
        cases += [("idle_beyond_deadline", "idle", 0), ("recover_long_idle", "valid", 32)]
    elif suite == "stall":
        cases += [("healthy_before_stall", "valid", 32),
                  (f"stalled_after_{edges}_edges", "watchdog", edges)]
    elif suite == "abort_control":
        cases += [("interrupted_no_clock", "abort", 0), ("recover_interrupted", "valid", 32)]
    else:
        cases += [(f"complete_{index}", "valid", 32) for index in range(3)]
    return cases


# The child imports only the retained auditor, never the current checkout.
# Comparisons normalize only absolute folder names in UART comparison receipts.
WORKER = r'''
import importlib.util, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("retained_audit", root / "source/experiments/max31855/audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
report = json.loads((root / "result.json").read_text())
errors, audits, pairs = [], 0, 0
def normalized(value):
    value = json.loads(json.dumps(value))
    for run in value.get("metrics", {}).get("runs", []):
        run["folder"] = pathlib.Path(run["folder"]).name
    return value
for record in report["simulations"]:
    if record["alone"]:
        continue
    name = record["name"]
    folder = root / name
    actual = audit.audit_run(folder)
    saved = json.loads((folder / "audit.json").read_text())
    if actual != saved or actual != record["audit"]:
        errors.append(name + ": recomputed audit differs from retained observations")
    if actual["passed"] != (not name.startswith("control-")):
        errors.append(name + ": unexpected audit outcome")
    audits += 1
    if not name.startswith("control-"):
        actual = audit.compare_uart([root / (name + "-isolated"), folder])
        saved = json.loads((folder / "uart-comparison.json").read_text())
        if normalized(actual) != normalized(saved) or normalized(actual) != normalized(record["uart_comparison"]):
            errors.append(name + ": recomputed UART comparison differs from retained observations")
        if not actual["passed"]:
            errors.append(name + ": recomputed UART comparison failed")
        pairs += 1
print(json.dumps(dict(passed=not errors, audits=audits, uart_pairs=pairs, errors=errors)))
'''


def verify(root, receipt):
    report = read(root / "result.json")
    require(report.get("schema") == "max31855-feasibility-v1", "unknown run schema")
    require(report.get("status") == "passed" and report.get("qualification") is True,
            "a completed, passing full qualification run is required")
    require(report.get("source_unchanged") is True and report.get("baseline") == BASELINE,
            "baseline/source stability assertion is missing")
    manifest = read(root / "source-manifest.json")
    require(set(manifest) == SOURCE_NAMES, "captured source manifest differs from required set")
    require(manifest == report["source_hashes"], "source manifests disagree")
    require(sha(root / "source-manifest.json") == report["source_manifest_sha256"],
            "source manifest hash mismatch")
    for name, digest in manifest.items():
        path = root / "source" / name
        require(path.is_file() and not path.is_symlink() and sha(path) == digest,
                "captured source hash mismatch: " + name)
    require(all(manifest[name] == digest for name, digest in RTL.items()), "frozen RTL mismatch")
    require(manifest["experiments/max31855/plan.md"] == report["plan_sha256"] == PLAN,
            "frozen plan mismatch")
    require((root / "source/experiments/max31855/plan.sha256").read_text().split()[0] == PLAN,
            "recorded plan checksum mismatch")
    require(manifest["experiments/max31855/profiles.json"] == PROFILE_HASH,
            "captured profile definitions changed")
    profiles = read(root / "source/experiments/max31855/profiles.json")
    require(len(profiles) == 8 and {item["name"] for item in profiles} == set(PROFILES),
            "sensor profile set mismatch")
    for profile in profiles:
        name = profile["name"]
        require(int(profile["raw_word"], 16) == RAW[name] and
                {key: value for key, value in profile.items() if key not in ("name", "raw_word")} == fields(name),
                "literal sensor profile mismatch: " + name)

    program_names = set(RAW) | set(CONTROLS) | {"uart"}
    require(set(report["programs"]) == program_names, "program image set mismatch")
    for name in sorted(program_names):
        path = root / (name + ".hex")
        lines = path.read_text().splitlines()
        expected_count = 20 if name == "uart" else 53
        require(len(lines) == report["programs"][name]["words"] == expected_count and
                all(re.fullmatch(r"[0-9a-fA-F]{4}", line) for line in lines),
                "program word format/count mismatch: " + name)
        require(sha(path) == report["programs"][name]["sha256"], "program hash mismatch: " + name)

    expected = matrix()
    simulations = report["simulations"]
    require(len(expected) == len(simulations) == 244 and
            {item["name"] for item in simulations} == set(expected), "full simulation matrix mismatch")
    by_name = {item["name"]: item for item in simulations}
    for name, wanted in expected.items():
        record, folder = by_name[name], root / name
        require(all(record.get(key) == value for key, value in wanted.items()),
                "simulation identity mismatch: " + name)
        require(sha(folder / "trace.csv") == record["trace_sha256"], "trace hash mismatch: " + name)
        meta, schedule = read(folder / "meta.json"), read(folder / "schedule.json")
        engine, profile = wanted["engine"], wanted["expected_profile"]
        meta_expected = {key: wanted[key] for key in ("engine", "phase_ns", "alone", "image", "suite")}
        meta_expected.update(mapping=MAPS[engine], uart_pin=UART_PINS[engine], watchdog=64,
                             raw_word=RAW[profile], expected_fields=fields(profile))
        require(all(meta.get(key) == value for key, value in meta_expected.items()),
                "observation metadata mismatch: " + name)
        observed = read(folder / "observed.json")
        require(set(observed) == {"stimulus_epoch_ns", "final_sensor_status", "trace_end_ns",
                                 "host_writes_during_stimulus"} and
                all(meta.get(key) == value for key, value in observed.items()),
                "raw observation metadata mismatch: " + name)
        require(schedule["clock_period_ns"] == 50 and schedule["half_period_clocks"] == 64,
                "timing contract mismatch: " + name)
        cases = [(case["name"], case["kind"], len(case["sample_ns"])) for case in schedule["cases"]]
        require(cases == case_matrix(wanted["suite"], wanted["stalled_edges"]) and
                record["cases"] == len(cases), "transaction matrix mismatch: " + name)
        if wanted["alone"]:
            require(record["audit"] is None, "isolated run unexpectedly has sensor audit: " + name)
        elif not name.startswith("control-"):
            require(record["audit"]["passed"] is True and record["uart_comparison"]["passed"] is True,
                    "accepted run did not pass: " + name)
            reference = root / (name + "-isolated")
            require(read(reference / "schedule.json") == schedule, "paired stimulus differs: " + name)

    controls = report["negative_controls"]
    require(len(controls) == 4 and {item["name"] for item in controls} == set(CONTROLS),
            "negative-control set mismatch")
    for control in controls:
        name = control["name"]
        code = CONTROLS[name][2]
        audit = by_name["control-" + name]["audit"]
        codes = [error["code"] for error in audit["errors"]]
        require(control["detected"] is True and control["required_error"] == code and
                control["errors"] == codes and code in codes and audit["passed"] is False,
                "negative control did not fail for intended reason: " + name)

    child = subprocess.run([sys.executable, "-I", "-B", "-c", WORKER, str(root)],
                           capture_output=True, text=True, timeout=600)
    require(child.returncode == 0, "retained auditor failed: " + child.stderr[-4000:])
    replay = json.loads(child.stdout)
    receipt["recomputed"] = replay
    require(replay["passed"] and replay["audits"] == 124 and replay["uart_pairs"] == 120,
            "saved observations failed re-audit: " + "; ".join(replay["errors"][:10]))
    receipt.update(status="passed", baseline=BASELINE, plan_sha256=PLAN,
                   result_sha256=sha(root / "result.json"),
                   source_manifest_sha256=sha(root / "source-manifest.json"),
                   source_files=len(manifest), program_images=len(program_names),
                   simulations=244, negative_controls=4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="completed full run directory")
    parser.add_argument("--output", type=Path, required=True, help="new receipt outside input directory")
    args = parser.parse_args()
    root, output = args.input.resolve(), args.output.resolve()
    if output == root or root in output.parents:
        parser.error("keep the verification receipt outside the captured evidence directory")
    if output.exists():
        parser.error("choose a new receipt path; earlier verification results are preserved")
    receipt = dict(schema="max31855-evidence-check-v1", status="failed", input=str(root),
                   checker_sha256=sha(__file__), limits=[
                       "Saved-output integrity and captured-auditor replay, not a fresh simulator run",
                       "RTL-only digital contract; no Linux, SDF, electrical or silicon result"])
    try:
        verify(root, receipt)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        receipt["error"] = str(error)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(status=receipt["status"], receipt=str(output), error=receipt.get("error"))))
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
