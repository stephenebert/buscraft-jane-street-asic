#!/usr/bin/env python3
"""Check current production RTL against the public stopped-clock reset contract."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("src/project.v", "src/programmable_output.v", "experiments/reset_compat/tb_compat.v")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def cases(mode):
    if mode == 1:
        return ["initial_sampled_startup", "default_sdk_stopped_clock_recovery"]
    result = ["initial_sampled_startup"]
    result += [f"stopped_reset_program{program}_{phase}_phase{offset}"
               for program in (0, 1) for phase in ("low", "high") for offset in (3, 11, 19)]
    for program in (0, 1):
        result += [f"repeated_reset_program{program}", f"sampled_reset_program{program}",
                   f"sampled_enable_retains_program{program}", f"unsampled_enable_retains_state{program}"]
    return result + ["reset_then_enable_release", "enable_then_reset_release",
                     "inflight_request_and_staged_byte_discarded"]


def executable(value):
    found = shutil.which(value)
    require(found is not None, "Required executable unavailable: " + value)
    path = Path(found).absolute()
    require(os.access(path, os.X_OK), "Required tool is not executable: " + str(path))
    return path


def run(output, compiler, runtime):
    require(output.parent == ROOT / "build", "Use a fresh direct child of build/")
    output.mkdir(parents=True, exist_ok=False)
    report_path = output / "report.json"
    started = time.monotonic()
    report = dict(schema="production-reset-interface-v1", status="incomplete", runs={},
                  scope="Finite public-pin digital reset contract on current production RTL.",
                  limitations=["RTL only; no mapped-cell, SDF, pad, pulse-width or metastability proof.",
                               "REQ is held zero through reset and two release edges.",
                               "No hardware access or production-source edits."])

    def save():
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")

    save()
    try:
        inputs = {name: sha(ROOT / name) for name in SOURCES}
        inputs["tools/check_reset_interface.py"] = sha(Path(__file__))
        report["input_sha256"] = inputs
        report["tools"] = {str(path): sha(path) for path in (compiler, runtime)}
        snapshot = output / "input"
        for name in inputs:
            destination = snapshot / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((ROOT / name).read_bytes())
        sources = [snapshot / name for name in SOURCES]
        binary = output / "simulation.vvp"
        command = [str(compiler), "-g2012", "-s", "tb_compat", "-o", str(binary), *map(str, sources)]
        report["compile_command"] = command
        save()
        with (output / "compile.log").open("x") as stream:
            result = subprocess.run(command, cwd=output, stdout=stream, stderr=subprocess.STDOUT, timeout=60)
        report["compile_returncode"] = result.returncode
        require(result.returncode == 0, "Reset contract compilation failed; inspect compile.log")
        for mode, name, count in ((0, "full-matrix", 898), (1, "default-sdk", 42)):
            folder = output / name
            folder.mkdir()
            command = [str(runtime), str(binary), "+mode=" + str(mode)]
            with (folder / "simulation.log").open("x") as stream:
                result = subprocess.run(command, cwd=folder, stdout=stream, stderr=subprocess.STDOUT, timeout=60)
            text = (folder / "simulation.log").read_text()
            observed = re.findall(r"^CASE (\S+) PASS$", text, re.M)
            terminal = re.search(r"^PASS reset_compat checks=(\d+) cases=(\d+)$", text, re.M)
            passed = (result.returncode == 0 and observed == cases(mode) and terminal is not None
                      and int(terminal[1]) == count and int(terminal[2]) == len(observed))
            report["runs"][name] = dict(command=command, passed=passed, returncode=result.returncode,
                                        cases=observed, checks=int(terminal[1]) if terminal else None)
            save()
            require(passed, "Reset contract failed: " + name)
            print(f"PASS {name}: {len(observed)} cases, {count} checks", flush=True)
        require(all(sha(ROOT / name) == digest for name, digest in inputs.items()), "Production input changed")
        require(all(sha(snapshot / name) == digest for name, digest in inputs.items()), "Tested snapshot changed")
        report.update(status="passed", inputs_unchanged=True)
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        report["artifacts"] = {str(path.relative_to(output)): sha(path) for path in output.rglob("*")
                               if path.is_file() and path != report_path}
        save()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    arguments = parser.parse_args()
    run(arguments.output.resolve(), executable(arguments.iverilog), executable(arguments.vvp))
