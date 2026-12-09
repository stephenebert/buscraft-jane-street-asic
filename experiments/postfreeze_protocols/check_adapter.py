#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bounded comparison of the original and aliased IHP functional reset."""
import argparse
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from experiments.postfreeze_protocols.run import (
    AMENDMENT_COMMIT, AMENDMENT_PATH, DEFAULT_GATES, MODELS, NATIVE,
    sha, save, tool_record, verify_frozen_source,
)

BENCH = "experiments/postfreeze_protocols/cell_tb.v"
ADAPTER = "experiments/postfreeze_protocols/simulation_adapter.sv"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gates", type=Path, default=DEFAULT_GATES,
                        help="Directory containing the original, hash-checked IHP cell models")
    parser.add_argument("--iverilog", type=Path, default=NATIVE / "iverilog",
                        help="Path to the Icarus Verilog compiler")
    parser.add_argument("--vvp", type=Path, default=NATIVE / "vvp",
                        help="Path to the Icarus Verilog runtime")
    parser.add_argument("--verilator", type=Path, default=NATIVE / "verilator",
                        help="Path to the Verilator compiler")
    args = parser.parse_args()
    gates = args.gates.resolve()
    tools = {name: getattr(args, name).resolve() for name in ("iverilog", "vvp", "verilator")}
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = {"schema": "postfreeze-cell-compatibility-v1", "status": "running",
              "amendment_commit": AMENDMENT_COMMIT, "source_hashes": {}, "cases": {}}
    try:
        for name in (AMENDMENT_PATH, BENCH, ADAPTER, "experiments/postfreeze_protocols/check_adapter.py",
                     "experiments/postfreeze_protocols/run.py", "experiments/postfreeze_protocols/verify.py"):
            dest = out / "sources" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
            report["source_hashes"][name] = sha(dest)
        amendment_hash = report["source_hashes"][AMENDMENT_PATH]
        report["source_verification"] = {
            AMENDMENT_PATH: verify_frozen_source(AMENDMENT_PATH, amendment_hash, AMENDMENT_COMMIT),
        }
        report["amendment_sha256"] = amendment_hash
        for name, expected in MODELS.items():
            if name.endswith(".nl.v"):
                continue
            src, dest = gates / name, out / "sources/gates" / name
            if sha(src) != expected:
                raise ValueError("Original IHP cell file differs")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            report["source_hashes"]["gates/" + name] = sha(dest)
        report["tools"] = {name: tool_record(tools[name]) for name in ("iverilog", "vvp", "verilator")}
        for simulator, alias in (("icarus", False), ("icarus", True),
                                 ("verilator", False), ("verilator", True)):
            name = simulator + ("-alias" if alias else "-original")
            case = out / name
            case.mkdir()
            expected_pass = simulator == "icarus" or alias
            binary = case / ("cell.vvp" if simulator == "icarus" else "cell.native")
            if simulator == "icarus":
                command = [str(tools["iverilog"]), "-g2012", "-s", "postfreeze_cell_tb", "-o", str(binary)]
                if alias:
                    command += ["-DCELL_DIRECT_ALIAS"]
            else:
                command = [str(tools["verilator"]), "--binary", "--timing", "-Wno-fatal", "-j", "2",
                           "--top-module", "postfreeze_cell_tb", "--Mdir", str(case / "obj"), "-o", str(binary)]
            command += [str(out / "sources/gates" / model) for model in MODELS if not model.endswith(".nl.v")]
            command += [str(out / "sources" / BENCH)]
            if alias:
                command += [str(out / "sources" / ADAPTER)]
            with (case / "compile.log").open("x") as log:
                compiled = subprocess.run(command, cwd=case, stdout=log, stderr=subprocess.STDOUT, timeout=120)
            record = {"expected_pass": expected_pass, "compile_command": command,
                      "compile_returncode": compiled.returncode, "status": "failed"}
            report["cases"][name] = record
            if compiled.returncode:
                raise RuntimeError("Cell compilation failed: " + name)
            run = ([str(tools["vvp"]), str(binary)] if simulator == "icarus" else [str(binary)])
            run += ["+TRACE=" + str(case / "cell.csv")]
            with (case / "simulation.log").open("x") as log:
                completed = subprocess.run(run, cwd=case, stdout=log, stderr=subprocess.STDOUT, timeout=20)
            with (case / "cell.csv").open() as source:
                rows = [{k: int(v) if v.lstrip("-").isdigit() else v for k, v in row.items()}
                        for row in csv.DictReader(source)]
            mismatches = [i for i, row in enumerate(rows) if row["q"] != row["expected"]]
            passed = completed.returncode == 0 and not mismatches and len(rows) == 22
            record.update(returncode=completed.returncode, run_command=run, trace=name + "/cell.csv",
                          trace_sha256=sha(case / "cell.csv"), observed_rows=rows,
                          mismatch_rows=mismatches, binary_sha256=sha(binary))
            if expected_pass:
                record["status"] = "passed" if passed else "failed"
            else:
                record["status"] = "expected-rejection" if completed.returncode and mismatches else "failed"
            save(case / "result.json", record)
            save(out / "result.json", report)
            print(name + ": " + record["status"], flush=True)
        names = ("icarus-original", "icarus-alias", "verilator-alias")
        traces = [report["cases"][name]["observed_rows"] for name in names]
        report["positive_traces_equal"] = traces[0] == traces[1] == traces[2]
        if not report["positive_traces_equal"] or any(case["status"] == "failed" for case in report["cases"].values()):
            raise RuntimeError("Cell compatibility acceptance failed")
        for name, expected in report["source_hashes"].items():
            if sha(out / "sources" / name) != expected:
                raise RuntimeError("Source snapshot changed")
        report["status"] = "passed"
    except Exception as error:
        report.update(status="failed", error=repr(error))
    save(out / "result.json", report)
    print(json.dumps({key: report.get(key) for key in ("status", "positive_traces_equal", "error")}), flush=True)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
