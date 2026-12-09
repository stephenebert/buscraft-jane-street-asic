#!/usr/bin/env python3
"""Measure existing pin tests against a declared set of isolated RTL mutations."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
INPUTS = (
    "src/programmable_output.v", "src/project.v", "test/Makefile", "test/tb.v",
    "test/test_programmable_output.py", "test/test_protocol_io.py",
    "tools/uart_program.py", "tools/protocol_program.py", "tools/protocol_host.py",
    "test/rtl_mutations.json", "tools/check_mutations.py",
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_hashes():
    return {name: sha(ROOT / name) for name in INPUTS}


def inspect_xml(path, expected):
    """An absent, malformed, skipped or wrong test is an infrastructure error."""
    if not path.exists():
        return None
    try:
        all_cases = list(ET.parse(path).iter("testcase"))
    except ET.ParseError:
        return None
    def name(case):
        return case.attrib.get("classname", "") + "." + case.attrib.get("name", "")
    # Cocotb also emits skipped entries for tests excluded by its filter.
    cases = [case for case in all_cases if name(case) in expected]
    if any(name(case) not in expected and case.find("skipped") is None
           for case in all_cases):
        return None
    names = [name(case) for case in cases]
    if Counter(names) != Counter(expected):
        return None
    if any(case.find("skipped") is not None or case.find("error") is not None
           for case in cases):
        return None
    return [{"name": name, "passed": case.find("failure") is None,
             "failure_type": (case.find("failure").get("error_type")
                              if case.find("failure") is not None else None),
             "simulation_ns": float(case.attrib.get("sim_time_ns", "0"))}
            for name, case in zip(names, cases)]


def classify_run(results, returncode, timed_out):
    if timed_out or not results:
        return "inconclusive"
    failed = [test for test in results if not test["passed"]]
    if not failed and returncode == 0:
        return "passed"
    if (failed and returncode != 0 and
            all(test["failure_type"] == "AssertionError" for test in failed)):
        return "detected"
    return "inconclusive"


def run_case(name, tests, output, env, make_args, timeout, mutation=None):
    directory = output / name
    directory.mkdir(parents=True, exist_ok=True)
    # Copy only declared text inputs; never rewrite the working tree's RTL.
    for relative in INPUTS:
        destination = directory / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, destination)
    mutated_hash = None
    if mutation is not None:
        path = directory / mutation["file"]
        source = path.read_text()
        if source.count(mutation["before"]) != 1:
            raise ValueError("Mutation anchor must match exactly once: " + name)
        path.write_text(source.replace(mutation["before"], mutation["after"], 1))
        mutated_hash = sha(path)
    # Each invocation recompiles, even when an existing output directory is reused.
    shutil.rmtree(directory / "test/sim_build", ignore_errors=True)
    xml = directory / "test/results.xml"
    xml.unlink(missing_ok=True)
    case_env = env.copy()
    # Cocotb's Makefile inserts this value into a shell assignment. Quote it
    # there and use \Z so recursive make does not interpret a terminal dollar.
    pattern = "^(?:" + "|".join(map(re.escape, tests)) + r")\Z"
    case_env["COCOTB_TEST_FILTER"] = shlex.quote(pattern)
    case_env["COCOTB_RANDOM_SEED"] = "20260920"
    command = ["make", "-C", str(directory / "test"), "sim",
               "HARDWARE_PROFILE=legacy-v1",
               "PYTHON=" + sys.executable, *make_args]
    started = time.monotonic()
    timed_out = False
    log = directory / "simulation.log"
    with log.open("w") as stream:
        process = subprocess.Popen(command, env=case_env, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            returncode = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            returncode = process.wait()
    results = inspect_xml(xml, tests)
    text = log.read_text(errors="replace")
    assertions = [line.strip() for line in text.splitlines() if "AssertionError" in line]
    outcome = classify_run(results, returncode, timed_out)
    record = {"id": name, "outcome": outcome, "tests": results,
              "expected_tests": tests, "returncode": returncode,
              "timed_out": timed_out, "wall_seconds": round(time.monotonic() - started, 3),
              "log": name + "/simulation.log", "log_sha256": sha(log),
              "assertion_messages": assertions[:4]}
    if mutation is not None:
        record.update({"purpose": mutation["purpose"], "file": mutation["file"],
                       "before": mutation["before"], "after": mutation["after"],
                       "mutated_source_sha256": mutated_hash})
    print(name + ": " + outcome, flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build/rtl-mutations")
    parser.add_argument("--output", type=Path, default=ROOT / "results/rtl_mutations.json")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    args.output = args.output.resolve()
    if args.output in {(ROOT / name).resolve() for name in INPUTS}:
        parser.error("Report output must not overwrite an experiment input")
    # A failed startup must not leave an older passing aggregate in place.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"status": "incomplete",
                                      "reason": "This invocation has not completed."}) + "\n")
    output = args.build_dir.resolve()
    if output == ROOT or ROOT.is_relative_to(output):
        parser.error("Build directory must not be the repository or its ancestor")
    output.mkdir(parents=True, exist_ok=True)
    catalog = json.loads((ROOT / "test/rtl_mutations.json").read_text())
    mutations = catalog["mutations"]
    control = catalog["control"]
    if not isinstance(mutations, list) or not mutations:
        raise ValueError("At least one mutation must be declared")
    identifiers = [case["id"] for case in mutations + [control]]
    if (len(set(identifiers)) != len(identifiers) or "baseline" in identifiers or
            any(re.fullmatch(r"[a-z][a-z0-9_]*", name) is None for name in identifiers)):
        raise ValueError("Invalid or duplicate mutation identifiers")
    for case in mutations + [control]:
        tests = case["tests"]
        if (not isinstance(tests, list) or not tests or
                any(not isinstance(test, str) or re.fullmatch(
                    r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+", test) is None for test in tests) or
                len(set(tests)) != len(tests)):
            raise ValueError("Each case needs unique qualified test names: " + case["id"])
        if case["file"] not in ("src/programmable_output.v", "src/project.v"):
            raise ValueError("Mutations must target a declared RTL source")
        if case["before"] == case["after"]:
            raise ValueError("Mutation must change source text")
        if (ROOT / case["file"]).read_text().count(case["before"]) != 1:
            raise ValueError("Mutation anchor must match exactly once: " + case["id"])
    before = source_hashes()
    env = os.environ.copy()
    # Explicit filtering and seed prevent a user's environment changing this experiment.
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES",
                "COCOTB_RESULTS_FILE", "SIM_BUILD", "VERILOG_SOURCES"):
        env.pop(key, None)
    local_bin = ROOT / ".venv/bin"
    if (local_bin / "cocotb-config").exists():
        env["PATH"] = str(local_bin) + os.pathsep + env["PATH"]
    bundled = ROOT / "build/tools/oss-cad-suite"
    make_args = []
    if (bundled / "bin/iverilog").exists():
        make_args = ["CMD=" + str(bundled / "bin/iverilog"),
                     "ICARUS_BIN_DIR=" + str(bundled / "libexec")]
    tests = sorted({test for case in mutations + [control] for test in case["tests"]})
    baseline = run_case("baseline", tests, output, env, make_args, args.timeout)
    records = []
    control_result = None
    if baseline["outcome"] == "passed":
        control_result = run_case(control["id"], control["tests"], output, env,
                                  make_args, args.timeout, control)
        for mutation in mutations:
            records.append(run_case(mutation["id"], mutation["tests"], output, env,
                                    make_args, args.timeout, mutation))
    stable = before == source_hashes()
    passed = (baseline["outcome"] == "passed" and control_result is not None and
              control_result["outcome"] == "passed" and stable and
              len(records) == len(mutations) and
              all(record["outcome"] == "detected" for record in records))
    report = {
        "status": "passed" if passed else "failed",
        "scope": "Existing external-pin tests applied to declared isolated RTL mutations.",
        "limitations": ["Hand-selected faults are not a statistical estimate of defect coverage.",
                        "This does not prove protocol compliance, analog behavior or absence of other bugs.",
                        "Compile errors, timeouts and missing tests do not count as detections."],
        "random_seed": 20260920, "cocotb_version": importlib.metadata.version("cocotb"),
        "source_sha256": before, "sources_stable": stable,
        "baseline": baseline, "equivalent_control": control_result,
        "mutation_count": len(mutations),
        "detected_count": sum(record["outcome"] == "detected" for record in records),
        "inconclusive_count": sum(record["outcome"] == "inconclusive" for record in records),
        "mutations": records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("Mutation validation: " + report["status"] + "; report: " + str(args.output))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
