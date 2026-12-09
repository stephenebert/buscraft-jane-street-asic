#!/usr/bin/env python3
"""Compare program analysis plus replay with an independent full-grid RTL test."""

import argparse
from collections import Counter
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_program_timing import (
    SOURCES, UART_FIELDS, analyze, digest, replay, validate_contract, write_json,
)
from tools.program_timing import UartCase, run_uart_case, uart_phase_cells

CONTRACT = ROOT / "examples/timing/uart_held_out.json"
PLAN = ROOT / "docs/timing-comparison-plan.md"
DECLARATION_REVISION = "4f2cb8115f9a7838d57e35c9c82d693f628ddf01"
EXTRA_SOURCES = ("tools/check_timing_comparison.py", "test/test_uart_timing_baseline.py")
IDENTITY = ("command", "bit_period_units", "start_phase_ps", "end_guard_clocks")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sources():
    return {name: file_hash(ROOT / name) for name in (*SOURCES, *EXTRA_SOURCES)}


def identity(case):
    return tuple(case[key] for key in IDENTITY)


def domain(contract):
    commands = validate_contract(contract)
    require(contract["protocol"] == "uart_rx", "comparison requires a UART receive contract")
    return [UartCase(command, period, cell["representative_ps"],
                     contract["timing"]["end_guard_clocks"])
            for period in contract["timing"]["bit_period_units"]
            for command in commands for cell in uart_phase_cells(period)]


def inspect_baseline(contract, metrics, analysis):
    """Audit exhaustive RTL evidence outside both measured workflows.

    Model results never enter the baseline simulator. Here, after measurement,
    every independent observation is compared with a separate model execution.
    """
    require(metrics.get("suite") == "uart_timing_grid_baseline" and metrics.get("status") == "passed",
            "RTL grid did not complete its expected suite")
    require(metrics.get("contract_sha256") == digest(contract), "RTL contract binding changed")
    expected_cases = domain(contract)
    records = metrics.get("cases", [])
    require(isinstance(records, list), "RTL cases must be a list")
    for row in records:
        require(all(type(row.get(field)) is int for field in IDENTITY), "RTL case identity must use integers")
        require(all(type(row.get(field)) is bool for field in UART_FIELDS if field != "readback"),
                "RTL flags must be boolean observations")
        require(row.get("readback") is None or type(row["readback"]) is int and 0 <= row["readback"] <= 255,
                "RTL readback must be a byte or unavailable")
    require(Counter(identity(row) for row in records) ==
            Counter((case.command, case.bit_period_units, case.start_phase_ps, case.end_guard_clocks)
                    for case in expected_cases), "RTL case coverage is incomplete, duplicated or changed")
    require(metrics.get("program_loads") == 1, "baseline must load the program only once")
    actual = {identity(row): row for row in records}
    failures = {period: dict(data=0, completion=0, ownership=0)
                for period in contract["timing"]["bit_period_units"]}
    case_counts = Counter()
    for case in expected_cases:
        key = (case.command, case.bit_period_units, case.start_phase_ps, case.end_guard_clocks)
        row = actual[key]
        require(all(field in row for field in UART_FIELDS), "RTL observation is missing a field")
        expected = run_uart_case(contract["program"], case)
        require(all(row[field] == expected[field] for field in UART_FIELDS),
                f"RTL and program model differ at {key}")
        # Reconstruct requirements from raw measurements, independently of any
        # pass flag or summary supplied by the simulator or analyzer.
        verdict = dict(data=row["readback"] == case.command,
                       completion=row["paused"] is True and row["fault"] is False,
                       ownership=row["released"] is True and row["ownership_ok"] is True)
        case_counts[case.bit_period_units] += 1
        for name, passed in verdict.items():
            failures[case.bit_period_units][name] += not passed
    baseline_rows = metrics.get("rows", [])
    require(Counter(row["bit_period_units"] for row in baseline_rows) == Counter(failures.keys()),
            "RTL timing rows are incomplete or duplicated")
    analyzed = {row["bit_period_units"]: row for row in analysis["rows"]}
    require(set(analyzed) == set(failures), "analysis timing rows differ from the contract")
    for row in baseline_rows:
        period = row["bit_period_units"]
        for candidate in (row, analyzed[period]):
            require(candidate["failed_cases_by_requirement"] == failures[period]
                    and candidate["cases"] == case_counts[period]
                    and candidate["passed"] is (not any(failures[period].values())),
                    f"timing-row summary differs at {period}")
    require(analysis["analyzed_cases"] == len(expected_cases), "analysis case count changed")
    return dict(passed=True, exact_observations_compared=len(expected_cases),
                timing_rows_compared=len(failures),
                observations_sha256=digest([{**dict(zip(IDENTITY, key)),
                                             **{field: actual[key][field] for field in UART_FIELDS}}
                                            for key in sorted(actual)]))


def direct_rtl(contract, directory):
    directory.mkdir(parents=True, exist_ok=True)
    begin = time.monotonic()
    contract_path = directory / "contract.json"
    metrics, xml, log = [directory / name for name in ("rtl-metrics.json", "results.xml", "simulation.log")]
    write_json(contract_path, contract)
    for path in (metrics, xml):
        path.unlink(missing_ok=True)
    shutil.rmtree(directory / "sim_build", ignore_errors=True)
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                "SIM_BUILD", "COCOTB_RESULTS_FILE"):
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(ROOT / "test") + os.pathsep + env.get("PYTHONPATH", "")
    env["UART_BASELINE_CONTRACT"], env["UART_BASELINE_METRICS"] = str(contract_path), str(metrics)
    command = ["make", "-C", str(directory), "-f", str(ROOT / "test/Makefile"), "sim",
               "HARDWARE_PROFILE=legacy-v1", "PROJECT_ROOT=" + str(ROOT), "PYTHON=" + sys.executable,
               "COCOTB_TEST_MODULES=test_uart_timing_baseline", "COCOTB_RESULTS_FILE=" + str(xml),
               "SIM_BUILD=" + str(directory / "sim_build")]
    cad = ROOT / "build/tools/oss-cad-suite"
    if (cad / "bin/iverilog").exists():
        command += ["CMD=" + str(cad / "bin/iverilog"), "ICARUS_BIN_DIR=" + str(cad / "libexec")]
    with log.open("w") as stream:
        process = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            process.wait(timeout=900)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise ValueError("full-grid RTL comparison exceeded 15 minutes")
    require(process.returncode == 0, "RTL baseline process failed; inspect its simulation.log")
    tests = list(ET.parse(xml).iter("testcase"))
    require(len(tests) == 1 and tests[0].get("name") == "uart_timing_grid_baseline"
            and tests[0].get("classname") == "test_uart_timing_baseline"
            and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")),
            "expected RTL grid test did not pass")
    observed = json.loads(metrics.read_text())
    require(observed.get("status") == "passed", "RTL baseline metrics are incomplete")
    artifacts = {path.name: file_hash(path) for path in (contract_path, metrics, xml, log)}
    elapsed = time.monotonic() - begin
    return dict(wall_seconds=round(elapsed, 6), cases=len(observed.get("cases", [])),
                artifacts=artifacts), observed


def analyzed_replay(contract, directory):
    directory.mkdir(parents=True, exist_ok=True)
    begin = time.monotonic()
    analysis, bundle = analyze(contract)
    write_json(directory / "bundle.json", bundle)
    analyzed_at = time.monotonic()
    actual = replay(bundle, directory / "replay")
    completed = time.monotonic()
    require(actual["passed"], "selected RTL replays failed")
    return dict(wall_seconds=round(completed - begin, 6),
                analysis_seconds=round(analyzed_at - begin, 6),
                replay_seconds=round(completed - analyzed_at, 6),
                analysis=analysis, bundle_sha256=digest(bundle), replay=actual)


def check_declaration():
    require(DECLARATION_REVISION is not None, "benchmark declaration has not been committed")
    for path in (CONTRACT, PLAN):
        relative = str(path.relative_to(ROOT))
        original = subprocess.check_output(["git", "show", DECLARATION_REVISION + ":" + relative], cwd=ROOT)
        require(original == path.read_bytes(), "predeclared workload or plan has changed: " + relative)


def validate_outputs(directory, report):
    directory, report = directory.resolve(), report.resolve()
    protected = {CONTRACT, PLAN} | {ROOT / name for name in (*SOURCES, *EXTRA_SOURCES)}
    require(report not in protected, "report path must not overwrite a comparison input")
    require(report != directory and directory not in report.parents,
            "report must be outside the per-run artifact directory")
    require(not any(path == directory or directory in path.parents for path in protected),
            "artifact directory must not contain comparison inputs")


def environment():
    cad = ROOT / "build/tools/oss-cad-suite/bin/iverilog"
    compiler = str(cad) if cad.exists() else shutil.which("iverilog")
    require(compiler is not None, "Icarus Verilog is required")
    version = subprocess.check_output([compiler, "-V"], stderr=subprocess.STDOUT, text=True).splitlines()[0]
    return dict(platform=platform.platform(), machine=platform.machine(),
                processor=platform.processor(), logical_cpus=os.cpu_count(),
                python=platform.python_version(), cocotb=importlib.metadata.version("cocotb"),
                simulator=version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build/timing-comparison")
    parser.add_argument("--output", type=Path, default=ROOT / "results/timing_comparison.json")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    try:
        validate_outputs(output, args.output)
    except ValueError as error:
        parser.error(str(error))
    report = dict(status="incomplete", runs=[], limitations=[
        "One deliberately constructed held-out UART revision; eight fixed byte values",
        "Only the declared timing grid and ideal common-phase synchronization model",
        "Both workflows must find the same failures; no unique-detection claim",
        "Runtime covers these implementations on one machine, not all optimized RTL strategies",
        "Checker performs model analysis plus selected RTL replays; baseline simulates every declared case",
        "No measured development-time savings, physical timing claim or competition selection prediction",
    ])
    write_json(args.output, report)
    try:
        check_declaration()
        contract = json.loads(CONTRACT.read_text())
        expected_cases = domain(contract)
        before = sources()
        report.update(contract=contract, contract_sha256=digest(contract),
                      declaration_revision=DECLARATION_REVISION, plan_sha256=file_hash(PLAN),
                      source_sha256=before, cases_per_run=len(expected_cases),
                      repetitions=args.repetitions,
                      environment=environment(),
                      timing_scope="Fresh simulator process and compilation per method; checker includes analysis, bundle export and replay; direct RTL includes one program load and all frames; evidence audit excluded from both")
        canonical_analysis = canonical_observations = None
        for number in range(1, args.repetitions + 1):
            order = ["analyzed_replay", "direct_rtl"] if number % 2 else ["direct_rtl", "analyzed_replay"]
            run = dict(repetition=number, order=order)
            report["runs"].append(run)
            directory = output / str(number)
            for method in order:
                print(f"Repetition {number}/{args.repetitions}: {method}", flush=True)
                if method == "direct_rtl":
                    run[method], observed = direct_rtl(contract, directory / method)
                else:
                    run[method] = analyzed_replay(contract, directory / method)
                write_json(args.output, report)
            begin = time.monotonic()
            analysis = run["analyzed_replay"]["analysis"]
            run["agreement"] = inspect_baseline(contract, observed, analysis)
            run["audit_seconds"] = round(time.monotonic() - begin, 6)
            run["sources_unchanged"] = sources() == before
            require(run["sources_unchanged"], "comparison sources changed while running")
            if canonical_analysis is None:
                canonical_analysis, canonical_observations = analysis, run["agreement"]["observations_sha256"]
            require(analysis == canonical_analysis and run["agreement"]["observations_sha256"] == canonical_observations,
                    "functional results changed between repetitions")
            write_json(args.output, report)
        baseline = [run["direct_rtl"]["wall_seconds"] for run in report["runs"]]
        checker = [run["analyzed_replay"]["wall_seconds"] for run in report["runs"]]
        report["summary"] = dict(direct_rtl_median_seconds=round(statistics.median(baseline), 6),
                                  analyzed_replay_median_seconds=round(statistics.median(checker), 6),
                                  direct_rtl_range_seconds=[min(baseline), max(baseline)],
                                  analyzed_replay_range_seconds=[min(checker), max(checker)],
                                  direct_over_checker_ratio=round(statistics.median(baseline) / statistics.median(checker), 3),
                                  contract_satisfied=canonical_analysis["contract_satisfied"],
                                  passing_rows=canonical_analysis["passing_rows"], total_rows=canonical_analysis["total_rows"],
                                  modeled_cases_per_run=canonical_analysis["analyzed_cases"],
                                  direct_rtl_cases_per_run=len(expected_cases),
                                  selected_rtl_replays_per_run=canonical_analysis["replay_cases"],
                                  exact_observations_match=True)
        check_declaration()
        require(sources() == before, "comparison sources changed")
        report["status"] = "passed"
    except (ValueError, OSError, KeyError, TypeError, ET.ParseError, subprocess.CalledProcessError) as error:
        report["status"], report["error"] = "failed", str(error)
    write_json(args.output, report)
    print(json.dumps({key: report[key] for key in ("status", "summary", "error") if key in report}))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
