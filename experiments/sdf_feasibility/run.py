#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a limited SDF simulator capability in a fresh output directory.

Confirming the expected limitation is not successful ASIC timing validation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
MODEL_HASHES = {
    "sg13cmos5l_stdcell.v": "b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2",
    "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.parent != ROOT / "build" or not output.name.startswith("sdf-capability-"):
        parser.error("Use a fresh build/sdf-capability-* directory")
    output.mkdir(exist_ok=False)
    suite = ROOT / "build/tools/oss-cad-suite"
    pdk = ROOT / "build/physical-closure-tools/pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog"
    models = [pdk / name for name in MODEL_HASHES]
    tools = [suite / path for path in (
        "bin/iverilog", "libexec/iverilog", "libexec/ivl", "libexec/ivlpp", "libexec/vvp")]
    report = dict(schema="sdf-cell-capability-v1", status="incomplete", full_sdf_validated=False,
                  physical_hardware_tested=False, commands=[],
                  limitations=["Only two cell paths are probed; no ASIC workload is simulated.",
                               "Unsupported sequential timing checks prevent full timing validation.",
                               "No interconnect, analog, metastability or silicon validation."])
    try:
        for model in models:
            if sha(model) != MODEL_HASHES[model.name]:
                raise ValueError("PDK model hash differs: " + str(model))
        tracked = models + tools + [HERE / name for name in ("probe.v", "probe.sdf", "run.py", "README.md")]
        before = {str(p.relative_to(ROOT)): sha(p) for p in tracked}
        report["input_sha256"] = before
        for name in ("probe.v", "probe.sdf"):
            (output / name).write_bytes((HERE / name).read_bytes())
        binary = output / "probe.vvp"
        commands = [
            [str(suite / "bin/iverilog"), "-g2012", "-gspecify", "-s", "tb", "-o", str(binary),
             str(output / "probe.v"), *map(str, models)],
            [str(suite / "libexec/vvp"), str(binary)],
        ]
        for label, command in zip(("compile", "simulation"), commands):
            entry = dict(stage=label, command=command)
            report["commands"].append(entry)
            try:
                result = subprocess.run(command, cwd=output, capture_output=True, timeout=30)
                data = result.stdout + result.stderr
                entry["exit_code"] = result.returncode
            except subprocess.TimeoutExpired as error:
                data = (error.stdout or b"") + (error.stderr or b"")
                entry["timed_out"] = True
            (output / (label + ".log")).write_bytes(data)
            if entry.get("exit_code") != 0:
                raise ValueError(label + " did not complete successfully")
        log = (output / "simulation.log").read_text()
        records = {}
        for line in log.splitlines():
            if line.startswith("t="):
                row = dict(re.findall(r"(\w+)=(\w+)", line))
                records[int(row.pop("t"))] = row
        checks = {
            "buffer_3ns_delay": records[21000]["a"] == "1" and records[21000]["x"] == "0"
                               and records[24000]["x"] == "1",
            "flipflop_2ns_delay": records[41000]["clk"] == "1" and records[41000]["q"] == "0"
                                 and records[43000]["q"] == "1",
            "timingcheck_explicitly_unsupported": "TIMINGCHECK not supported" in log,
            "setup_violation_not_detected": records[60000]["d"] == "0"
                                           and records[61000]["clk"] == "1"
                                           and records[63000]["q"] == "0"
                                           and all(row["notifier"] == "x" for row in records.values()),
            "inputs_unchanged": before == {str(p.relative_to(ROOT)): sha(p) for p in tracked},
        }
        report["checks"] = checks
        if not all(checks.values()):
            raise ValueError("Observed capability differs; inspect raw logs")
        report["status"] = "expected_simulator_limitation_confirmed"
    except Exception as error:
        report.update(status="probe_failed_or_changed", error=repr(error))
    report["artifacts"] = {p.name: sha(p) for p in output.iterdir() if p.is_file()}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(status=report["status"], full_sdf_validated=False, report=str(output / "report.json"))))
    return 0 if report["status"] == "expected_simulator_limitation_confirmed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
