#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Execute compiled synthetic controls separately from the eight Linux boots."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
PLAN_SHA = "9d80b41f2d5d8b3a8e1abfe1f324210164ea98127fdf78ce7117f4d365655306"
READ_PLAN_SHA = "74dc4b53c85a97ff892fd06d4ac486479ba95255c1964bb25fad7c2f5b04a889"
LABELS = ["NONE", "OPEN_CIRCUIT", "SHORT_TO_GND", "OPEN_CIRCUIT|SHORT_TO_GND",
          "SHORT_TO_VCC", "OPEN_CIRCUIT|SHORT_TO_VCC", "SHORT_TO_GND|SHORT_TO_VCC",
          "OPEN_CIRCUIT|SHORT_TO_GND|SHORT_TO_VCC"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def expected_controls():
    path = ROOT / "experiments/max31855_fault_display/plan.json"
    if sha(path) != PLAN_SHA:
        raise ValueError("acceptance plan changed")
    plan = json.loads(path.read_text())
    cases = []
    for profile, row in plan["actual_linux_profiles"].items():
        cases.append(("profile_" + profile, ["decode", row.split()[1].split("=")[1]], row + "\n"))
    for word, row in plan["extra_decoder_controls"].items():
        cases.append(("extra_" + word, ["decode", word], row + "\n"))
    for summary in range(2):
        for detail in range(8):
            word = f"{0x01941400 | summary << 16 | detail:08x}"
            if summary != bool(detail):
                suffix = f"status=INVALID_FRAME faults={LABELS[detail]} issue=FAULT_MISMATCH thermocouple_mC=INVALID ambient_mC=INVALID_FRAME"
            elif detail:
                suffix = f"status=FAULT faults={LABELS[detail]} issue=NONE thermocouple_mC=INVALID ambient_mC=UNQUALIFIED"
            else:
                suffix = "status=OK faults=NONE issue=NONE thermocouple_mC=25250.0000 ambient_mC=20000.0000"
            cases.append((f"status_{summary}_{detail}", ["decode", word], "MX_DISPLAY raw=" + word + " " + suffix + "\n"))
    cases.append(("layout_valid", ["layout", "valid"], "layout_return=0\n"))
    for name in plan["metadata_rejections"]:
        cases.append(("layout_" + name, ["layout", name], "layout_return=-22\n"))
    for length in plan["bad_scan_lengths"]:
        cases.append(("length_" + str(length), ["length", str(length)], "format_return=-22\n"))
    read_path = ROOT / "experiments/max31855_fault_display/read_controls_plan.json"
    if sha(read_path) != READ_PLAN_SHA:
        raise ValueError("read-result control plan changed")
    for case in json.loads(read_path.read_text())["cases"]:
        cases.append((case["name"], ["read", case["argument"]], case["stdout"]))
    return cases


def controls(binary):
    records = []
    for name, arguments, expected in expected_controls():
        result = subprocess.run([str(binary)] + arguments, capture_output=True, text=True)
        records.append(dict(name=name, arguments=arguments, stdout=result.stdout, stderr=result.stderr,
                            returncode=result.returncode, expected=expected,
                            passed=result.returncode == 0 and result.stdout == expected and not result.stderr))
    return dict(schema="max31855-fault-display-controls-v1", error_abi="linux", plan_sha256=PLAN_SHA,
                binary_sha256=sha(binary), runner_sha256=sha(__file__), read_plan_sha256=READ_PLAN_SHA, cases=records,
                passed=all(c["passed"] for c in records),
                scope="Compiled synthetic decoder/metadata controls; these are not additional Linux or sensor runs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = controls(args.binary.resolve())
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps(dict(passed=result["passed"], cases=len(result["cases"]))))
    raise SystemExit(not result["passed"])
