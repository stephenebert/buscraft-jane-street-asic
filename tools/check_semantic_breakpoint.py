#!/usr/bin/env python3
"""Run the frozen first-disagreement I2C experiment against unchanged RTL.

All products go into a new output directory. A failed or interrupted run is
preserved and cannot be mistaken for a completed result.
"""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
INPUTS = (
    "docs/archive/plans/semantic-breakpoint-plan.md", "experiments/semantic_breakpoint.py",
    "test/test_semantic_breakpoint.py", "tools/check_semantic_breakpoint.py",
    "tools/protocol_program.py", "tools/uart_program.py",
    "test/test_programmable_output.py", "test/tb.v", "test/requirements.txt",
    "src/project.v", "src/programmable_output.v",
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def source_hashes():
    return {name: sha(ROOT / name) for name in INPUTS}


def run(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report_path = output / "report.json"
    report = {"schema": "protocol-semantic-breakpoint-v1", "status": "incomplete",
              "scope": "Host-assisted paired peripheral interpretations on public-pin RTL",
              "limitations": [
                  "Constructed byte-register semantics; no claim of a commercial device defect.",
                  "One controlled I2C write/read fixture, not an arbitrary-traffic target.",
                  "Scripted bounded host selection; no human-latency or physical-device validation.",
                  "Digital simulation without SDF, analog pads, jitter or metastability.",
                  "Established differential-execution ingredients; originality is not proved by this test.",
                  "No new production RTL, hardware requirement, speed or area advantage claimed.",
              ]}
    write(report_path, report)
    before = source_hashes()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    # Reproducible experiment inputs must already be committed. Unrelated WIP is allowed.
    for name in INPUTS:
        frozen = subprocess.check_output(["git", "show", revision + ":" + name], cwd=ROOT)
        if hashlib.sha256(frozen).hexdigest() != before[name]:
            raise ValueError("Experiment input differs from committed source: " + name)
    report.update(source_revision=revision, source_sha256=before,
                  python=sys.version.split()[0], cocotb=importlib.metadata.version("cocotb"))
    write(report_path, report)
    makefile, log, xml, metrics = [output / name for name in
                                 ("Makefile", "simulation.log", "results.xml", "metrics.json")]
    makefile.write_text("\n".join([
        "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
        "COCOTB_TEST_MODULES = test_semantic_breakpoint",
        "VERILOG_SOURCES = " + " ".join(str(ROOT / name) for name in
                                        ("src/programmable_output.v", "src/project.v", "test/tb.v")),
        "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim", "",
    ]))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES",
                "VERILOG_SOURCES", "SIM_BUILD", "COCOTB_RESULTS_FILE",
                "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM"):
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = os.pathsep.join((str(ROOT), str(ROOT / "test")))
    env["SEMANTIC_BREAKPOINT_OUTPUT"] = str(metrics)
    env["COCOTB_RANDOM_SEED"] = "20260927"
    command = ["make", "-C", str(output), "-f", str(makefile), "sim",
               "PYTHON=" + sys.executable, "COCOTB_RESULTS_FILE=" + str(xml),
               "SIM_BUILD=" + str(output / "sim_build")]
    suite = ROOT / "build/tools/oss-cad-suite"
    compiler = suite / "bin/iverilog"
    if compiler.exists():
        command += ["CMD=" + str(compiler), "ICARUS_BIN_DIR=" + str(suite / "libexec")]
    else:
        resolved = shutil.which("iverilog")
        if resolved is None:
            raise RuntimeError("Icarus Verilog is required; see test/README.md")
        compiler = Path(resolved)
    report["compiler"] = {"path": str(compiler), "sha256": sha(compiler)}
    report["command"] = command
    write(report_path, report)
    started, timed_out = time.monotonic(), False
    with log.open("w") as stream:
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=180)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    observed = json.loads(metrics.read_text()) if metrics.exists() else {}
    try:
        tests = list(ET.parse(xml).iter("testcase"))
    except (OSError, ET.ParseError):
        tests = []
    xml_ok = (len(tests) == 1 and tests[0].get("name") == "semantic_breakpoint_public_pin_gate"
              and tests[0].get("classname") == "test_semantic_breakpoint"
              and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")))
    cases = observed.get("cases", [])
    # Exact identities are frozen in the bench; independently require the full matrix here.
    expected = set()
    for polarity in ("forward", "reverse"):
        for selection in ("immediate", "stop_commit"):
            for delay in (0, 128, 4096):
                expected.add("paired_{}_{}_{}".format(polarity, selection, delay))
            for boundary in ("restart", "stop"):
                expected.add("fixed_{}_{}_{}".format(polarity, selection, boundary))
        expected.add("paired_{}_stop".format(polarity))
    expected |= {"late_switch_immediate", "late_switch_stop_commit", "watchdog_no_choice",
                 "host_stop_before_launch", "reset_during_hold", "early_response_rejected"}
    identities = [row.get("id") for row in cases]
    cases_ok = (len(identities) == len(expected) and set(identities) == expected
                and all(row.get("passed") is True for row in cases))
    artifacts = {str(path.relative_to(output)): sha(path) for path in output.rglob("*")
                 if path.is_file() and path != report_path and "sim_build" not in path.parts}
    unchanged = source_hashes() == before
    passed = (observed.get("status") == "passed" and cases_ok and xml_ok and unchanged
              and not timed_out and process.returncode == 0)
    report.update(status="passed" if passed else "failed", sources_unchanged=unchanged,
                  xml_passed=xml_ok, exact_case_matrix_passed=cases_ok, cases=cases,
                  firmware=observed.get("firmware"), observations=observed,
                  artifacts=artifacts, returncode=process.returncode, timed_out=timed_out,
                  elapsed_seconds=round(time.monotonic() - started, 3))
    write(report_path, report)
    print(json.dumps({"status": report["status"], "cases": len(cases),
                      "elapsed_seconds": report["elapsed_seconds"], "report": str(report_path)}))
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        return run(args)
    except Exception as exc:
        print("Semantic breakpoint experiment failed: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
