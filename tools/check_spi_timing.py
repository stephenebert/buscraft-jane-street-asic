#!/usr/bin/env python3
"""Analyze two SPI programs, then replay their timing evidence against RTL."""

import argparse
from collections import Counter
from dataclasses import asdict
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
sys.path.insert(0, str(ROOT))
from tools.spi_timing_contract import Machine, TimingCase, analyze_width, requirements, run_case
from tools.hardware_profile import profile as hardware_profile
from tools.spi_timing_program import spi_timing_program

INPUTS = (
    "src/programmable_output.v", "src/project.v", "test/tb.v", "test/Makefile",
    "test/test_programmable_output.py", "tools/uart_program.py", "tools/protocol_program.py",
    "tools/spi_timing_contract.py", "tools/spi_timing_program.py",
    "tools/check_spi_timing.py", "test/test_spi_timing_contract.py",
    "tools/hardware_profile.py", "test/flex_timing_pins.py", "test/flex_timing_tb.v",
    "experiments/flexibility/rtl/flex_core.v", "experiments/flexibility/rtl/flex_top.v",
    "experiments/flexibility/rtl/flex_loader.v",
)
FIELDS = ("response", "command_readback", "setup_units", "hold_units",
          "response_sample_units", "response_enabled", "ownership_ok", "fault", "paused", "released")


def hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in INPUTS}


def json_write(path, document):
    path.write_text(json.dumps(document, indent=2) + "\n")


def make_replay_cases(programs, profile="legacy-v1"):
    cases = []
    for variant, program in programs.items():
        specs = [TimingCase(byte, 5, 4, phase) for byte in range(256) for phase in (0, 8)]
        specs += [TimingCase(byte, 5, 4, phase) for byte in (0xA6, 0x59) for phase in (1, 15)]
        specs += [TimingCase(byte, 12, 12, phase)
                  for byte in (0, 1, 0x7F, 0x80, 0xA6, 0x59, 0x55, 0xFF)
                  for phase in (0, 1, 8, 15)]
        for case in specs:
            result = run_case(program.words, case, machine_type=lambda words: Machine(words, profile))
            cases.append(dict(id=f"{variant}-{case.high_clocks}-{case.low_clocks}-{case.command:02x}-{case.phase_units}",
                              variant=variant, program=program.words, **asdict(case),
                              required_setup_units=16, required_hold_units=16,
                              expected={field: result[field] for field in FIELDS}))
    return cases


def validate_replay(xml, metrics, cases):
    try:
        tests = list(ET.parse(xml).iter("testcase"))
        actual = json.loads(metrics.read_text())
    except (OSError, ET.ParseError, json.JSONDecodeError):
        return False, {}, []
    passed = (len(tests) == 1 and tests[0].get("name") == "spi_timing_witnesses_replay"
              and tests[0].get("classname") == "test_spi_timing_contract"
              and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped"))
              and actual.get("status") == "passed" and actual.get("mismatches") == []
              and Counter(row.get("id") for row in actual.get("cases", []))
              == Counter(case["id"] for case in cases))
    by_id = {row["id"]: row for row in actual.get("cases", [])}
    # Recheck exact observations independently of the cocotb pass/fail result.
    for case in cases:
        row = by_id.get(case["id"], {})
        passed &= all(row.get(field) == expected for field, expected in case["expected"].items())
    summaries = []
    if passed:
        for variant in ("baseline", "early_reply"):
            selected = [case for case in cases if case["variant"] == variant
                        and case["high_clocks"] == 5 and case["low_clocks"] == 4]
            counts = dict.fromkeys(("response", "capture", "drive", "completion", "setup", "hold"), 0)
            for case in selected:
                for name, satisfied in requirements(by_id[case["id"]], case["command"]).items():
                    counts[name] += not satisfied
            summaries.append(dict(variant=variant, cases=len(selected), failed_cases_by_requirement=counts))
    return bool(passed), by_id, summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--hardware-profile", choices=("legacy-v1", "flex-v2"), default="legacy-v1")
    parser.add_argument("--engine", type=int, default=0)
    args = parser.parse_args()
    selected_profile = hardware_profile(args.hardware_profile, args.engine)
    if args.output is None:
        args.output = ROOT / ("results/spi_timing_contract.json" if args.hardware_profile == "legacy-v1" else
                              "results/spi_timing_contract_flex_engine%d.json" % args.engine)
    if args.output.resolve() in {(ROOT / name).resolve() for name in INPUTS}:
        parser.error("output must not overwrite an input")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    json_write(args.output, {"status": "incomplete"})
    build = ROOT / ("build/spi-timing-contract" if args.hardware_profile == "legacy-v1" else
                    "build/spi-timing-contract-flex-v2-engine%d" % args.engine)
    build.mkdir(parents=True, exist_ok=True)
    xml, metrics, log, case_path = (build / name for name in
                                   ("results.xml", "rtl-metrics.json", "simulation.log", "cases.json"))
    for path in (xml, metrics, case_path):
        path.unlink(missing_ok=True)
    shutil.rmtree(build / "sim_build", ignore_errors=True)
    before, started = hashes(), time.monotonic()
    programs = {variant: spi_timing_program(variant, profile=args.hardware_profile) for variant in ("baseline", "early_reply")}
    analysis = {}
    for variant, program in programs.items():
        rows = [analyze_width(program.words, high, low, args.hardware_profile)
                for high in range(4, 13) for low in range(4, 13)]
        analysis[variant] = dict(program_words=program.words, word_count=len(program.words),
                                 analyzed_byte_phase_classes=sum(row["byte_phase_classes"] for row in rows),
                                 passing_width_pairs=sum(row["passed"] for row in rows), widths=rows)
        print(f"Analyzed {variant}: {analysis[variant]['passing_width_pairs']}/81 width pairs pass.", flush=True)
    cases = make_replay_cases(programs, args.hardware_profile)
    json_write(case_path, {"core_period_ns": 50, "units_per_core_period": 16, "cases": cases})
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES",
                "VERILOG_SOURCES", "SIM_BUILD", "COCOTB_RESULTS_FILE"):
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(ROOT / "test") + os.pathsep + env.get("PYTHONPATH", "")
    env["SPI_TIMING_CASES"], env["SPI_TIMING_METRICS"] = str(case_path), str(metrics)
    env["COCOTB_RANDOM_SEED"] = "20260921"
    env["TIMING_HARDWARE_PROFILE"], env["TIMING_ENGINE"] = args.hardware_profile, str(args.engine)
    command = ["make", "-C", str(build), "-f", str(ROOT / "test/Makefile"), "sim",
               "HARDWARE_PROFILE=" + args.hardware_profile, "PROJECT_ROOT=" + str(ROOT), "PYTHON=" + sys.executable,
               "COCOTB_TEST_MODULES=test_spi_timing_contract", "COCOTB_RESULTS_FILE=" + str(xml),
               "SIM_BUILD=" + str(build / "sim_build")]
    if args.hardware_profile == "flex-v2":
        command.append("VERILOG_SOURCES=" + " ".join(str(ROOT / name) for name in
                       (*selected_profile["rtl_sources"], "test/flex_timing_tb.v")))
    bundled = Path(os.environ.get("OSS_CAD_SUITE", ROOT / "build/tools/oss-cad-suite"))
    if (bundled / "bin/iverilog").exists():
        command += ["CMD=" + str(bundled / "bin/iverilog"),
                    "ICARUS_BIN_DIR=" + os.environ.get("ICARUS_BIN_DIR", str(bundled / "libexec"))]
    timed_out = False
    with log.open("w") as stream:
        process = subprocess.Popen(command, env=env, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=600)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    replay_ok, by_id, summaries = validate_replay(xml, metrics, cases)
    selected = {variant: next(row for row in result["widths"]
                             if row["high_clocks"] == 5 and row["low_clocks"] == 4)
                for variant, result in analysis.items()}
    supported_control = all(next(row for row in result["widths"]
                                if row["high_clocks"] == row["low_clocks"] == 12)["passed"]
                            for result in analysis.values())
    established = (not selected["baseline"]["passed"] and selected["early_reply"]["passed"]
                   and supported_control and bool(summaries)
                   and summaries[0]["failed_cases_by_requirement"]["setup"] > 0
                   and not any(summaries[1]["failed_cases_by_requirement"].values()))
    unchanged = hashes() == before
    passed = replay_ok and established and unchanged and not timed_out and process.returncode == 0
    demo_ids = [f"{variant}-5-4-a6-1" for variant in programs]
    report = dict(
        status="passed" if passed else "failed",
        hardware_profile=args.hardware_profile, engine=args.engine,
        scope="Bounded digital program timing analysis with independent RTL pin replay",
        contract=dict(core_period_ns=50, required_setup_units=16, required_hold_units=16,
                      units_per_core_period=16, high_widths=list(range(4, 13)), low_widths=list(range(4, 13)),
                      commands="all 256 byte values", phase_classes=["zero with external/core/sample tie order", "0 < phase < period"],
                      input_sync="two fixed stages, old second stage consumed by instruction",
                      transaction="one mode-0 command byte followed by its echo under one CS assertion"),
        limitations=["The tighter 5/4-clock workload is outside the original generator's documented 12/12 minimum",
                     "Setup and hold are chosen receiver requirements, not a universal SPI specification",
                     "Continuous phase bounds use an analytical event-order argument, not a machine-checked proof",
                     "No jitter, independent pin skew, metastability, analog delays, mapped timing or silicon claims",
                     "Only two manually supplied programs are compared; no automatic repair or optimality claim",
                     "The corrected program can update MISO before a falling edge; peers must accept the stated setup/hold contract"],
        source_sha256=before, sources_unchanged=unchanged,
        python=sys.version.split()[0], cocotb=importlib.metadata.version("cocotb"),
        analysis=analysis, replay=dict(passed=replay_ok, cases=len(cases), summaries=summaries,
                                      examples=[by_id[key] for key in demo_ids if key in by_id]),
        correction_established=established, returncode=process.returncode, timed_out=timed_out,
        artifacts={str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in (xml, metrics, log, case_path) if path.exists()},
        elapsed_seconds=round(time.monotonic() - started, 3),
    )
    json_write(args.output, report)
    print(json.dumps(dict(status=report["status"], report=str(args.output),
                          analyzed_classes=sum(v["analyzed_byte_phase_classes"] for v in analysis.values()),
                          rtl_replays=len(cases), elapsed_seconds=report["elapsed_seconds"])))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
