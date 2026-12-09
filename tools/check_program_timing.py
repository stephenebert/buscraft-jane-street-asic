#!/usr/bin/env python3
"""Check supplied program words against a bounded SPI or UART timing contract.

Analysis writes a detachable replay bundle. --replay-only checks that bundle
against independent RTL pins without running the instruction interpreter.
Analysis exits 0 for a satisfied contract, 1 for a counterexample, and 2 for
invalid input or failed evidence reproduction. Replay-only exits 0 on a match.
"""

import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.program_timing import ProgramMachine, UartCase, analyze_uart_period, checked_commands, run_uart_case, uart_phase_cells, uart_requirements
from tools.spi_timing_contract import TimingCase, phase_bounds, requirements, run_case
from tools.check_spi_timing import FIELDS as SPI_FIELDS
from tools.hardware_profile import profile as hardware_profile

SOURCES = ("src/programmable_output.v", "src/project.v", "test/tb.v", "test/Makefile",
           "test/test_programmable_output.py", "tools/uart_program.py", "tools/protocol_program.py",
           "tools/spi_timing_contract.py", "tools/program_timing.py", "tools/check_spi_timing.py",
           "tools/spi_timing_program.py", "tools/check_program_timing.py",
           "test/test_spi_timing_contract.py", "test/test_uart_timing_contract.py",
           "tools/hardware_profile.py", "test/flex_timing_pins.py", "test/flex_timing_tb.v",
           "experiments/flexibility/rtl/flex_top.v", "experiments/flexibility/rtl/flex_loader.v",
           "experiments/flexibility/rtl/flex_core.v", "src/flex_top.v", "src/flex_loader.v", "src/flex_core.v")
UART_FIELDS = ("readback", "paused", "fault", "released", "ownership_ok")


def digest(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def source_hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCES}


def write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + "\n")


def integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} through {high}")
    return value


def contract_profile(contract):
    """Bind the route descriptor; waveform adapters require independent wires."""
    name = contract.get("hardware_profile", "legacy-v1")
    routing_fields = {"pin_mapping", "writable_mask"} & set(contract)
    if name == "flex-v3":
        if routing_fields != {"pin_mapping", "writable_mask"}:
            raise ValueError("flex-v3 timing contracts require pin_mapping and writable_mask")
        if not isinstance(contract["pin_mapping"], list):
            raise ValueError("pin_mapping must be a JSON list")
        integer(contract["writable_mask"], 0, 15, "writable_mask")
    elif routing_fields:
        raise ValueError("routing declarations require flex-v3")
    selected = hardware_profile(name, contract.get("engine", 0),
                                contract.get("pin_mapping"), contract.get("writable_mask"))
    if name == "flex-v3" and len(set(selected["pin_mapping"])) != 4:
        raise ValueError("timing adapters require four distinct physical wires; aliases are outside this model")
    return selected


def validate_contract(contract):
    expected = {"schema_version", "name", "protocol", "program", "commands", "timing", "model"}
    if not isinstance(contract, dict) or set(contract) - {"hardware_profile", "engine", "pin_mapping", "writable_mask"} != expected:
        raise ValueError("contract fields must be exactly: " + ", ".join(sorted(expected)))
    if type(contract["schema_version"]) is not int or contract["schema_version"] != 1:
        raise ValueError("unsupported schema version")
    if not isinstance(contract["name"], str) or not contract["name"]:
        raise ValueError("contract name must be a nonempty string")
    if contract["protocol"] not in ("spi_echo", "uart_rx"):
        raise ValueError("only spi_echo and uart_rx are supported")
    if contract["model"] != "ideal_two_stage_common_phase":
        raise ValueError("unsupported uncertainty model; no assumption may be silently discarded")
    if not isinstance(contract["program"], list):
        raise ValueError("program must be a list of executable 16-bit integer words")
    selected = contract_profile(contract)
    ProgramMachine(contract["program"], profile=selected["name"])
    if contract["commands"] == "all":
        commands = list(range(256))
    else:
        commands = contract["commands"]
        if not isinstance(commands, list) or not commands or len(commands) > 256:
            raise ValueError("commands must be 'all' or a nonempty list of bytes")
        for command in commands:
            integer(command, 0, 255, "command")
        if len(set(commands)) != len(commands):
            raise ValueError("duplicate commands")
    timing = contract["timing"]
    fields = ({"high_clocks", "low_clocks", "setup_clocks", "hold_clocks"}
              if contract["protocol"] == "spi_echo" else {"bit_period_units", "end_guard_clocks"})
    if not isinstance(timing, dict) or set(timing) != fields:
        raise ValueError("unexpected or missing timing fields")
    axes = ("high_clocks", "low_clocks") if contract["protocol"] == "spi_echo" else ("bit_period_units",)
    for axis in axes:
        values = timing[axis]
        if not isinstance(values, list) or not values or len(values) > 256:
            raise ValueError(f"{axis} needs 1..256 explicit values")
        for value in values:
            integer(value, 1 if axis != "bit_period_units" else 16,
                    256 if axis != "bit_period_units" else 4096, axis)
        if values != sorted(set(values)):
            raise ValueError(f"{axis} must be sorted and unique")
    if contract["protocol"] == "spi_echo":
        for field in ("setup_clocks", "hold_clocks"):
            integer(timing[field], 1, 64, field)
        if len(timing["high_clocks"]) * len(timing["low_clocks"]) > 256:
            raise ValueError("at most 256 SPI width pairs per contract")
    else:
        integer(timing["end_guard_clocks"], 0, 1024, "end guard")
    return commands


def spi_model(words, case, profile="legacy-v1", writable_mask=15):
    return run_case(words, case, machine_type=lambda program: ProgramMachine(program, initial_inputs=10, profile=profile), writable_mask=writable_mask)


def analyze_spi(words, high, low, commands, setup, hold, profile="legacy-v1", writable_mask=15):
    commands = checked_commands(commands)
    failures = dict.fromkeys(("response", "capture", "drive", "completion", "setup", "hold"), 0)
    minimum_setup = minimum_hold = 10**9
    counterexample = None
    for command in commands:
        for phase in (0, 8):
            case = TimingCase(command, high, low, phase)
            result = spi_model(words, case, profile, writable_mask)
            verdict = requirements(result, command, setup * 16, hold * 16)
            lower_setup, lower_hold = phase_bounds(result, phase)
            minimum_setup, minimum_hold = min(minimum_setup, lower_setup), min(minimum_hold, lower_hold)
            verdict["setup"], verdict["hold"] = lower_setup >= setup * 16, lower_hold >= hold * 16
            for key, passed in verdict.items():
                failures[key] += not passed
            if counterexample is None and not all(verdict.values()):
                # Whole-cycle requirements make midpoint failures concrete for
                # both affine open-phase bounds. Fail if this invariant changes.
                assert not all(requirements(result, command, setup * 16, hold * 16).values())
                counterexample = dict(**asdict(case), violated=[key for key, passed in verdict.items() if not passed],
                                      expected={key: result[key] for key in SPI_FIELDS})
    return dict(high_clocks=high, low_clocks=low, cases=len(commands) * 2,
                passed=not any(failures.values()), failed_cases_by_requirement=failures,
                setup_infimum_units=minimum_setup, hold_infimum_units=minimum_hold,
                counterexample=counterexample)


def replay_case(contract, case, reason):
    words = contract["program"]
    profile = contract.get("hardware_profile", "legacy-v1")
    writable_mask = contract.get("writable_mask", 15)
    if contract["protocol"] == "uart_rx":
        result, fields = run_uart_case(words, case, profile=profile, writable_mask=writable_mask), UART_FIELDS
        extra = {}
    else:
        result, fields = spi_model(words, case, profile, writable_mask), SPI_FIELDS
        # The legacy replay backend validates these metadata fields. They are
        # observation units, not a verdict: the contract is independently bound.
        extra = dict(required_setup_units=contract["timing"]["setup_clocks"] * 16,
                     required_hold_units=contract["timing"]["hold_clocks"] * 16)
    identity = asdict(case)
    return dict(id=digest(identity)[:24], reason=reason, program=words, **identity, **extra,
                expected={key: result[key] for key in fields})


def analyze(contract):
    commands = validate_contract(contract)
    words, timing, protocol = contract["program"], contract["timing"], contract["protocol"]
    profile = contract.get("hardware_profile", "legacy-v1")
    writable_mask = contract.get("writable_mask", 15)
    if protocol == "uart_rx":
        rows = [analyze_uart_period(words, period, commands, timing["end_guard_clocks"], profile, writable_mask)
                for period in timing["bit_period_units"]]
        case_type, fields = UartCase, ("command", "bit_period_units", "start_phase_ps", "end_guard_clocks")
    else:
        rows = [analyze_spi(words, high, low, commands, timing["setup_clocks"], timing["hold_clocks"], profile, writable_mask)
                for high in timing["high_clocks"] for low in timing["low_clocks"]]
        case_type, fields = TimingCase, ("command", "high_clocks", "low_clocks", "phase_units")
    cases = {}
    for row in rows:
        if not row["passed"] and row["counterexample"] is None:
            raise ValueError("failed timing row has no concrete counterexample")
        if row["counterexample"]:
            counterexample = row["counterexample"]
            case = case_type(**{field: counterexample[field] for field in fields})
            entry = replay_case(contract, case, "counterexample")
            cases[entry["id"]] = entry
    passing = [row for row in rows if row["passed"]]
    # Independent controls at the first, middle and last passing grid rows.
    # Every counterexample is replayed, but these controls are explicitly a
    # subset of passing cases. Analysis coverage is not RTL replay coverage.
    if passing:
        selected = {0, len(passing) // 2, len(passing) - 1}
        payloads = sorted(set(commands) & {0, 0x55, 0xA6, 0xFF}) or commands[:1]
        for index in sorted(selected):
            row = passing[index]
            phases = (uart_phase_cells(row["bit_period_units"]) if protocol == "uart_rx"
                      else [{"representative_ps": phase} for phase in (0, 8)])
            for command in payloads:
                for phase in phases:
                    case = (UartCase(command, row["bit_period_units"], phase["representative_ps"], timing["end_guard_clocks"])
                            if protocol == "uart_rx" else TimingCase(command, row["high_clocks"], row["low_clocks"], phase["representative_ps"]))
                    entry = replay_case(contract, case, "passing_control")
                    cases.setdefault(entry["id"], entry)
    summary = dict(contract_satisfied=all(row["passed"] for row in rows),
                   rows=rows, analyzed_cases=sum(row["cases"] for row in rows),
                   passing_rows=len(passing), total_rows=len(rows), commands_checked=len(commands),
                   all_byte_values=set(commands) == set(range(256)),
                   counterexamples=sum(not row["passed"] for row in rows),
                   replay_cases=len(cases))
    bundle = dict(schema_version=1, protocol=protocol, contract=contract,
                  contract_sha256=digest(contract), program_sha256=digest(words),
                  analysis=summary, analysis_sha256=digest(summary),
                  cases=list(cases.values()), cases_sha256=digest(list(cases.values())))
    return summary, bundle


def validate_bundle(bundle):
    fields = {"schema_version", "protocol", "contract", "contract_sha256", "program_sha256",
              "analysis", "analysis_sha256", "cases", "cases_sha256"}
    if (not isinstance(bundle, dict) or set(bundle) != fields or
            type(bundle.get("schema_version")) is not int or bundle["schema_version"] != 1):
        raise ValueError("unsupported replay bundle")
    commands = validate_contract(bundle["contract"])
    contract = bundle["contract"]
    if (bundle["protocol"] != contract["protocol"] or bundle["contract_sha256"] != digest(contract)
            or bundle["program_sha256"] != digest(contract["program"])):
        raise ValueError("replay bundle does not match its contract and program")
    cases = bundle["cases"]
    if not isinstance(cases, list) or not cases or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("empty or duplicate replay cases")
    analysis = bundle["analysis"]
    if digest(cases) != bundle["cases_sha256"] or digest(analysis) != bundle["analysis_sha256"]:
        raise ValueError("analysis or replay manifest has changed")
    summary_fields = {"contract_satisfied", "rows", "analyzed_cases", "passing_rows", "total_rows",
                      "commands_checked", "all_byte_values", "counterexamples", "replay_cases"}
    if not isinstance(analysis, dict) or set(analysis) != summary_fields:
        raise ValueError("unexpected analysis summary fields")
    rows, timing = analysis["rows"], contract["timing"]
    if bundle["protocol"] == "uart_rx":
        domain = [(period,) for period in timing["bit_period_units"]]
        row_keys = ("bit_period_units",)
    else:
        domain = [(high, low) for high in timing["high_clocks"] for low in timing["low_clocks"]]
        row_keys = ("high_clocks", "low_clocks")
    if Counter(tuple(row[key] for key in row_keys) for row in rows) != Counter(domain):
        raise ValueError("analysis rows do not cover the declared timing grid")
    expected_counts = dict(contract_satisfied=all(row["passed"] for row in rows),
                           analyzed_cases=sum(row["cases"] for row in rows),
                           passing_rows=sum(row["passed"] for row in rows), total_rows=len(rows),
                           commands_checked=len(commands), all_byte_values=set(commands) == set(range(256)),
                           counterexamples=sum(not row["passed"] for row in rows), replay_cases=len(cases))
    if any(analysis[key] != value for key, value in expected_counts.items()):
        raise ValueError("analysis coverage counts disagree")
    expected = set(UART_FIELDS if bundle["protocol"] == "uart_rx" else SPI_FIELDS)
    if any(case["program"] != contract["program"] or set(case["expected"]) != expected for case in cases):
        raise ValueError("replay case program or observations do not match the bundle")
    for case in cases:
        identity_fields = set(UartCase.__dataclass_fields__ if bundle["protocol"] == "uart_rx" else TimingCase.__dataclass_fields__)
        allowed = {"id", "reason", "program", "expected"} | identity_fields
        if bundle["protocol"] == "spi_echo":
            allowed |= {"required_setup_units", "required_hold_units"}
        if set(case) != allowed:
            raise ValueError("unexpected replay case fields")
        if case["command"] not in commands or case.get("reason") not in ("counterexample", "passing_control"):
            raise ValueError("replay case is outside the contract")
        timing = contract["timing"]
        if bundle["protocol"] == "uart_rx":
            identity = {field: case[field] for field in UartCase.__dataclass_fields__}
            UartCase(**identity)
            valid = (case["bit_period_units"] in timing["bit_period_units"] and
                     case["end_guard_clocks"] == timing["end_guard_clocks"])
        else:
            identity = {field: case[field] for field in TimingCase.__dataclass_fields__}
            TimingCase(**identity)
            valid = (case["high_clocks"] in timing["high_clocks"] and case["low_clocks"] in timing["low_clocks"]
                     and case["required_setup_units"] == timing["setup_clocks"] * 16
                     and case["required_hold_units"] == timing["hold_clocks"] * 16)
        if not valid or case["id"] != digest(identity)[:24]:
            raise ValueError("replay waveform identity is outside the contract")
        satisfied = all(case_requirements(contract, case, case["expected"]).values())
        if satisfied != (case["reason"] == "passing_control"):
            raise ValueError("replay case classification disagrees with its observations")
    by_id = {case["id"]: case for case in cases}
    identity_fields = UartCase.__dataclass_fields__ if bundle["protocol"] == "uart_rx" else TimingCase.__dataclass_fields__
    counterexample_ids = set()
    for row in rows:
        row_fields = ({"bit_period_units", "bit_period_clocks", "phase_cells"}
                      if bundle["protocol"] == "uart_rx" else
                      {"high_clocks", "low_clocks", "setup_infimum_units", "hold_infimum_units"})
        row_fields |= {"cases", "passed", "failed_cases_by_requirement", "counterexample"}
        if set(row) != row_fields or type(row["passed"]) is not bool:
            raise ValueError("unexpected timing row fields or verdict")
        if bool(row["passed"]) != (not any(row["failed_cases_by_requirement"].values())):
            raise ValueError("row verdict and failures disagree")
        expected_cases = len(commands) * (len(uart_phase_cells(row["bit_period_units"]))
                                         if bundle["protocol"] == "uart_rx" else 2)
        if row["cases"] != expected_cases:
            raise ValueError("row byte/phase coverage disagrees")
        witness = row["counterexample"]
        if row["passed"]:
            if witness is not None:
                raise ValueError("passing row has a counterexample")
            continue
        if not isinstance(witness, dict):
            raise ValueError("failed row has no counterexample")
        key = digest({field: witness[field] for field in identity_fields})[:24]
        case = by_id.get(key)
        if (case is None or case["reason"] != "counterexample" or case["expected"] != witness["expected"]
                or any(case[field] != row[field] for field in row_keys)):
            raise ValueError("counterexample replay is missing or changed")
        violated = [key for key, passed in case_requirements(contract, case, case["expected"]).items() if not passed]
        if sorted(violated) != sorted(witness["violated"]):
            raise ValueError("counterexample requirements disagree")
        counterexample_ids.add(key)
    if counterexample_ids != {case["id"] for case in cases if case["reason"] == "counterexample"}:
        raise ValueError("unbound counterexample replay")


def case_requirements(contract, case, observed):
    if contract["protocol"] == "uart_rx":
        return uart_requirements(observed, case["command"])
    timing = contract["timing"]
    return requirements(observed, case["command"], timing["setup_clocks"] * 16, timing["hold_clocks"] * 16)


def replay(bundle, directory):
    validate_bundle(bundle)
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    case_path, metrics, xml, log = [directory / name for name in
                                  ("cases.json", "rtl-metrics.json", "results.xml", "simulation.log")]
    for stale in (metrics, xml):
        stale.unlink(missing_ok=True)
    shutil.rmtree(directory / "sim_build", ignore_errors=True)
    write_json(case_path, bundle)
    prefix, module, suite = (("UART", "test_uart_timing_contract", "uart_timing_witnesses_replay")
                             if bundle["protocol"] == "uart_rx" else
                             ("SPI", "test_spi_timing_contract", "spi_timing_witnesses_replay"))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                "SIM_BUILD", "COCOTB_RESULTS_FILE"):
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(ROOT / "test") + os.pathsep + env.get("PYTHONPATH", "")
    env[prefix + "_TIMING_CASES"], env[prefix + "_TIMING_METRICS"] = str(case_path), str(metrics)
    selected = contract_profile(bundle["contract"])
    env["TIMING_HARDWARE_PROFILE"], env["TIMING_ENGINE"] = selected["name"], str(selected["engine"])
    env["TIMING_PIN_MAPPING"] = json.dumps(selected["pin_mapping"])
    env["TIMING_WRITABLE_MASK"] = str(selected["writable_mask"])
    command = ["make", "-C", str(directory), "-f", str(ROOT / "test/Makefile"), "sim",
               "HARDWARE_PROFILE=" + selected["name"], "PROJECT_ROOT=" + str(ROOT), "PYTHON=" + sys.executable,
               "COCOTB_TEST_MODULES=" + module, "COCOTB_RESULTS_FILE=" + str(xml),
               "SIM_BUILD=" + str(directory / "sim_build")]
    if selected["name"] in ("flex-v2", "flex-v3"):
        command.append("VERILOG_SOURCES=" + " ".join(str(ROOT / name) for name in
                       (*selected["rtl_sources"], "test/flex_timing_tb.v")))
    cad = Path(os.environ.get("OSS_CAD_SUITE", ROOT / "build/tools/oss-cad-suite"))
    if (cad / "bin/iverilog").exists():
        command += ["CMD=" + str(cad / "bin/iverilog"), "ICARUS_BIN_DIR=" + os.environ.get("ICARUS_BIN_DIR", str(cad / "libexec"))]
    before = source_hashes()
    with log.open("w") as stream:
        process = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            process.wait(timeout=600)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    try:
        tests = list(ET.parse(xml).iter("testcase"))
        observed = json.loads(metrics.read_text())
        names_ok = len(tests) == 1 and tests[0].get("name") == suite and tests[0].get("classname") == module
        valid_test = names_ok and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped"))
        records = observed.get("cases", [])
        identities_ok = Counter(row["id"] for row in records) == Counter(case["id"] for case in bundle["cases"])
        actual = {row["id"]: row for row in records}
        exact = all(all(actual.get(case["id"], {}).get(key) == value for key, value in case["expected"].items())
                    for case in bundle["cases"])
        passed = process.returncode == 0 and valid_test and identities_ok and exact and observed.get("status") == "passed" and observed.get("mismatches") == []
    except (OSError, ET.ParseError, json.JSONDecodeError, KeyError, TypeError):
        passed, actual = False, {}
    unchanged = before == source_hashes()
    violations = [{"id": case["id"], "requirements": [key for key, satisfied in
                   case_requirements(bundle["contract"], case, actual[case["id"]]).items() if not satisfied]}
                  for case in bundle["cases"] if passed and case["reason"] == "counterexample"]
    return dict(passed=bool(passed and unchanged), cases=len(bundle["cases"]),
                counterexamples_reproduced=len(violations), violations=violations,
                sources_unchanged=unchanged, source_sha256=before, returncode=process.returncode,
                bundle_sha256=digest(bundle), artifacts={path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                                      for path in (case_path, metrics, xml, log) if path.exists()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--contract", type=Path)
    source.add_argument("--replay-only", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--replay", action="store_true", help="independently replay analysis evidence against RTL")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report_path = output / "report.json"
    inputs = [args.contract or args.replay_only] + [ROOT / name for name in SOURCES]
    if any(path.resolve() in {report_path, output / "bundle.json", output / "replay/cases.json"} for path in inputs):
        parser.error("output would overwrite an input")
    write_json(report_path, {"status": "incomplete"})
    try:
        if args.replay_only:
            bundle = json.loads(args.replay_only.read_text())
            result = replay(bundle, output / "replay")
            report = dict(status="reproduced" if result["passed"] else "failed", replay=result)
            code = 0 if result["passed"] else 2
        else:
            contract = json.loads(args.contract.read_text())
            before = source_hashes()
            summary, bundle = analyze(contract)
            write_json(output / "bundle.json", bundle)
            result = replay(bundle, output / "replay") if args.replay else None
            complete = before == source_hashes() and (result is None or result["passed"])
            status = ("satisfied" if summary["contract_satisfied"] else "counterexample") if complete else "failed"
            report = dict(status=status, contract=contract, contract_sha256=digest(contract),
                          analysis=summary, replay=result, source_sha256=before,
                          limitations=["Only the explicit bit-period/width grid is checked; no interpolation between rates",
                                       "All common starting phases are covered by the stated ideal event-order partition",
                                       "No jitter, independent pin skew, analog pad delay or variable synchronization latency",
                                       "Passing RTL controls are a subset of modeled cases; every emitted counterexample is replayed when requested"])
            code = 2 if not complete else 0 if summary["contract_satisfied"] else 1
    except (ValueError, KeyError, TypeError, OSError) as error:
        report, code = dict(status="failed", error=str(error)), 2
    write_json(report_path, report)
    print(json.dumps(dict(status=report["status"], report=str(report_path))))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
