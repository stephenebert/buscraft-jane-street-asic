#!/usr/bin/env python3
"""Run the frozen STM32 nominal-waveform comparison; not a generic contract API.

The model evaluates affine phase bounds. A separate cocotb comparator receives
only firmware, stimulus and exact picosecond limits, then measures public pins.
Exit 0 means valid evidence, including a rejected relevance hypothesis.
"""

import argparse
from collections import Counter
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_gate_timing import exact_value, simulator
from tools.check_program_timing import SOURCES, spi_model, write_json
from tools.check_spi_timing import FIELDS
from tools.spi_timing_contract import TimingCase, phase_bounds, requirements

PLAN_COMMIT = "877ee77a9439dd8ccb231b04bd0866bde421a58c"
FROZEN = {
    "docs/spi-datasheet-plan.md": "5d94ce01fdfcabb315a746dd05a570c7196a0e3a13776144f99e28ea54364d72",
    "experiments/spi_datasheet_contract.json": "65c91a2b4990a7c73347eb0a07ee1bd43337faf44d44e8b7d017b42059420081",
}
EXTRA = ("tools/check_spi_datasheet.py", "test/test_spi_datasheet_contract.py",
         "tools/check_gate_timing.py", "tools/check_timing_toolchain.py",
         "examples/timing/spi_original_hold5.json", "examples/timing/spi_reordered_hold5.json")
UNIT_PS = 3125


def hashes(paths):
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def exact(actual, expected, label):
    if not exact_value(actual, expected):
        raise ValueError("evidence mismatch: " + label)


def verdict(result, command, setup_ps, hold_ps):
    answer = requirements(result, command, 0, 0)
    answer["setup"] = min(result["setup_units"]) * UNIT_PS >= setup_ps
    answer["hold"] = min(result["hold_units"]) * UNIT_PS >= hold_ps
    return answer


def make_cases(contract):
    cases = []
    for name, words in contract["programs"].items():
        for command in contract["rtl"]["commands"]:
            for phase in contract["rtl"]["phase_units"]:
                cases.append(dict(id=f"{name}_{command:02x}_phase{phase}", kind="main", program=words,
                                  command=command, phase_units=phase,
                                  high_clocks=contract["waveform"]["high_clocks"],
                                  low_clocks=contract["waveform"]["low_clocks"],
                                  required_setup_ps=contract["requirements_ps"]["setup"],
                                  required_hold_ps=contract["requirements_ps"]["hold"]))
    for control in contract["controls"]:
        case = {key: value for key, value in control.items() if key not in ("program_name", "scope")}
        case.update(kind="control", program=contract["programs"][control["program_name"]])
        cases.append(case)
    exact(len(cases), 67, "declared case count")
    return cases


def analyze(contract):
    results = {}
    for name, words in contract["programs"].items():
        rows = []
        for command in range(256):
            for phase in contract["model"]["phase_units"]:
                case = TimingCase(command, contract["waveform"]["high_clocks"],
                                  contract["waveform"]["low_clocks"], phase)
                raw = spi_model(words, case)
                setup, hold = (value * UNIT_PS for value in phase_bounds(raw, phase))
                checks = verdict(raw, command, **{key + "_ps": value for key, value
                                                 in contract["requirements_ps"].items()})
                checks.update(setup=setup >= contract["requirements_ps"]["setup"],
                              hold=hold >= contract["requirements_ps"]["hold"])
                rows.append(dict(command=command, phase_class="boundary" if phase == 0 else "open",
                                 representative_phase_units=phase, setup_infimum_ps=setup,
                                 hold_infimum_ps=hold, requirements=checks))
        results[name] = dict(cases=len(rows), passed=all(all(row["requirements"].values()) for row in rows),
                             setup_infimum_ps=min(row["setup_infimum_ps"] for row in rows),
                             hold_infimum_ps=min(row["hold_infimum_ps"] for row in rows),
                             failed_classes=[row for row in rows if not all(row["requirements"].values())],
                             phase_classes=rows)
    return results


def run_rtl(cases, output, compiler, make_args):
    case_path, metrics, xml, log = [output / name for name in
                                    ("cases.json", "rtl-metrics.json", "results.xml", "simulation.log")]
    write_json(case_path, {"cases": cases})
    for path in (ROOT, output, Path(sys.executable), compiler):
        if not re.fullmatch(r"[A-Za-z0-9_./+\-]+", str(path)):
            raise ValueError("replay paths must use Make/shell-safe characters")
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "COCOTB_TEST_MODULES",
                "MODULE", "TOPLEVEL", "GATES", "VERILOG_SOURCES", "SIM_BUILD", "SIM",
                "COCOTB_RESULTS_FILE", "COMPILE_ARGS", "EXTRA_ARGS", "SIM_ARGS", "PLUSARGS",
                "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "PYTHONOPTIMIZE"):
        env.pop(key, None)
    env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), str(compiler.parent), env.get("PATH", "")))
    env["PYTHONPATH"] = os.pathsep.join((str(ROOT), str(ROOT / "test")))
    env["COCOTB_RANDOM_SEED"] = "20260924"
    env["SPI_DATASHEET_CASES"], env["SPI_DATASHEET_METRICS"] = str(case_path), str(metrics)
    command = ["make", "-C", str(output), "-f", str(ROOT / "test/Makefile"), "sim",
               "HARDWARE_PROFILE=legacy-v1", "PROJECT_ROOT=" + str(ROOT), "PYTHON=" + sys.executable,
               "COCOTB_TEST_MODULES=test_spi_datasheet_contract", "COCOTB_RESULTS_FILE=" + str(xml),
               "SIM_BUILD=" + str(output / "sim_build")] + make_args
    with log.open("w") as stream:
        process = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            process.wait(timeout=600)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise ValueError("RTL comparison timed out")
    if process.returncode:
        raise ValueError(f"RTL comparison exited {process.returncode}; see {log}")
    return command


def check_rtl(cases, output):
    tree = ET.parse(output / "results.xml")
    tests = list(tree.iter("testcase"))
    if (len(tests) != 1 or tests[0].get("name") != "spi_datasheet_peer"
            or tests[0].get("classname") != "test_spi_datasheet_contract"
            or any(list(tree.iter(tag)) for tag in ("failure", "error", "skipped"))):
        raise ValueError("expected exactly one passing comparator test")
    for element in tree.iter():
        for field, expected in (("tests", "1"), ("failures", "0"), ("errors", "0"), ("skipped", "0")):
            if field in element.attrib:
                exact(element.get(field), expected, "XML " + field)
    data = json.loads((output / "rtl-metrics.json").read_text())
    for field, expected in dict(suite="spi_datasheet_peer", status="passed", core_period_ps=50000,
                                unit_ps=UNIT_PS, control_mismatches=[]).items():
        exact(data.get(field), expected, "metrics " + field)
    if "exception" in data:
        raise ValueError("comparator recorded an exception")
    rows = data["cases"]
    exact(Counter(row["id"] for row in rows), Counter(case["id"] for case in cases), "case identities")
    by_id = {row["id"]: row for row in rows}
    summaries, controls = {}, []
    for case in cases:
        row = by_id[case["id"]]
        raw = spi_model(case["program"], TimingCase(*(case[key] for key in
                                                    ("command", "high_clocks", "low_clocks", "phase_units"))))
        for field in FIELDS:
            exact(row[field], raw[field], case["id"] + " " + field)
        # The pin fixture records its initial state; the model starts from that
        # same state and records only subsequent transitions.
        trace = raw["miso_transitions"]
        if not trace or trace[0]["time_units"] != 0:
            trace = [dict(time_units=0, value=1, enabled=False)] + trace
        expected = dict(miso_transitions=trace, hold_lower_bound=raw["hold_censored"],
                        ownership_violations=[], kind=case["kind"],
                        setup_ps=[value * UNIT_PS for value in raw["setup_units"]],
                        hold_ps=[value * UNIT_PS for value in raw["hold_units"]],
                        required_setup_ps=case["required_setup_ps"], required_hold_ps=case["required_hold_ps"],
                        cs_assert_units=32 * 16 + case["phase_units"],
                        cs_release_units=(40 + 16 * (case["high_clocks"] + case["low_clocks"])) * 16 + case["phase_units"])
        expected["observation_end_units"] = expected["cs_release_units"] + 32 * 16
        expected["requirements"] = verdict(raw, case["command"], case["required_setup_ps"], case["required_hold_ps"])
        expected["failed_requirements"] = [key for key, value in expected["requirements"].items() if not value]
        exact(set(row), {"id", *FIELDS, *expected}, case["id"] + " field coverage")
        for field, value in expected.items():
            exact(row[field], value, case["id"] + " " + field)
        if case["kind"] == "control":
            exact(row["failed_requirements"], case["expected_failures"], case["id"] + " sensitivity")
            controls.append(dict(id=case["id"], failed_requirements=row["failed_requirements"],
                                 minimum_setup_ps=min(row["setup_ps"]), minimum_hold_ps=min(row["hold_ps"])))
        else:
            name = case["id"].split("_")[0]
            summaries.setdefault(name, []).append(row)
    return dict(cases=len(rows), primary_cases=sum(len(rows) for rows in summaries.values()),
                all_observations_and_verdicts_match=True, sensitivity_controls=controls,
                programs={name: dict(cases=len(rows), passed=all(not row["failed_requirements"] for row in rows),
                                     minimum_sampled_setup_ps=min(min(row["setup_ps"]) for row in rows),
                                     minimum_sampled_hold_ps=min(min(row["hold_ps"]) for row in rows),
                                     failing_case_ids=[row["id"] for row in rows if row["failed_requirements"]])
                          for name, rows in summaries.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="new artifact directory")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report_path = output / "report.json"
    report = dict(schema_version=1, status="incomplete", plan_commit=PLAN_COMMIT,
                  decision="unresolved", source_access="Manufacturer-hosted indexed text; local PDF downloads failed",
                  limitations=["Ideal nominal 2 MHz waveform, not a complete STM32 clock or electrical model",
                               "No SDF, pad loading, clock tolerance, jitter, skew or metastability",
                               "Ordinary comparator shares the existing public-pin stimulus/measurement fixture",
                               "No runtime, developer-effort, originality or selection advantage is inferred",
                               "Existing program behavior was known before this relevance check"])
    write_json(report_path, report)
    started = time.monotonic()
    try:
        for path, expected in FROZEN.items():
            exact(hashes([ROOT / path])[str(ROOT / path)], expected, "frozen " + path)
        contract = json.loads((ROOT / "experiments/spi_datasheet_contract.json").read_text())
        for name, words in contract["programs"].items():
            exact(words, json.loads((ROOT / f"examples/timing/spi_{name}_hold5.json").read_text())["program"],
                  "unchanged " + name + " firmware")
        compiler, make_args = simulator()
        paths = sorted({ROOT / name for name in (*SOURCES, *EXTRA, *FROZEN)} | {compiler})
        report["input_sha256"] = before = hashes(paths)
        report["tools"] = dict(python=sys.version.split()[0], cocotb=importlib.metadata.version("cocotb"),
                               iverilog=str(compiler), iverilog_version=subprocess.check_output(
                                   [str(compiler), "-V"], stderr=subprocess.STDOUT, text=True).splitlines()[0])
        report["contract"] = contract
        model = analyze(contract)
        write_json(output / "model.json", model)
        report["model"] = {name: {key: value for key, value in row.items() if key != "phase_classes"}
                           for name, row in model.items()}
        cases = make_cases(contract)
        report["rtl_command"] = run_rtl(cases, output, compiler, make_args)
        report["rtl"] = check_rtl(cases, output)
        report["inputs_unchanged"] = hashes(paths) == before
        exact(report["inputs_unchanged"], True, "source stability")
        both_pass = all(row["passed"] for row in model.values())
        rtl_pass = all(row["passed"] for row in report["rtl"]["programs"].values())
        if not (both_pass and rtl_pass):
            # A failing affine bound at an unsampled fractional phase requires
            # a concrete RTL witness; this frozen runner never invents one.
            raise ValueError("a main requirement failed: concrete phase/coverage review required")
        report.update(status="passed", decision="reject_real_receiver_failure_demonstration",
                      conclusion="Both unchanged programs satisfy the selected modeled STM32 requirements; ordinary RTL assertions agree.")
    except Exception as error:
        report.update(status="failed", decision="unresolved", error=f"{type(error).__name__}: {error}")
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    report["artifact_sha256"] = hashes([path for path in sorted(output.rglob("*"))
                                        if path.is_file() and path != report_path])
    write_json(report_path, report)
    print(json.dumps(dict(status=report["status"], decision=report["decision"], report=str(report_path))))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
