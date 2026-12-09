#!/usr/bin/env python3
"""Replay an identity-bound SPI/UART export using only public RTL pins.

This consumer does not evaluate a timing model or verify producer row summaries.
It checks the supplied cases, exact measured observations and concrete required
behavior. A matching exported counterexample is a successful evidence replay.
"""

import sys


BLOCKED_IMPORTS = (
    "tools.program_timing", "tools.spi_timing_contract", "tools.check_program_timing",
    "tools.conventional_timing_workflow", "tools.check_workflow_comparison",
    "tools.check_spi_timing", "tools.check_gate_timing",
    "program_timing", "spi_timing_contract", "check_program_timing",
    "conventional_timing_workflow", "check_workflow_comparison",
)
IMPORT_ATTEMPTS = []


class ModelImportBlocker:
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == name or fullname.startswith(name + ".") for name in BLOCKED_IMPORTS):
            IMPORT_ATTEMPTS.append(fullname)
            raise ImportError("detached replay forbids model/producer import: " + fullname)
        return None


IMPORT_BLOCKER = ModelImportBlocker()
sys.meta_path.insert(0, IMPORT_BLOCKER)
for _name in tuple(sys.modules):
    if any(_name == name or _name.startswith(name + ".") for name in BLOCKED_IMPORTS):
        raise ImportError("model/producer was loaded before detached replay: " + _name)

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
SUITE = "workflow_export_replay"
MODULE = "test_workflow_comparison_replay"
CORE_PS, UNIT_PS = 50000, 3125
SPI_FIELDS = {"response", "command_readback", "setup_units", "hold_units",
              "response_sample_units", "response_enabled", "ownership_ok",
              "fault", "paused", "released"}
UART_FIELDS = {"readback", "paused", "fault", "released", "ownership_ok"}
SOURCES = ("src/programmable_output.v", "src/project.v", "test/tb.v", "test/Makefile",
           "test/test_programmable_output.py", "test/flex_timing_pins.py",
           "tools/uart_program.py", "tools/hardware_profile.py", "tools/protocol_program.py",
           "test/test_spi_timing_contract.py", "test/test_uart_timing_contract.py",
           "test/test_workflow_comparison_replay.py", "tools/replay_workflow_export.py")


class IdentityError(ValueError):
    pass


def need(condition, message):
    if not condition:
        raise ValueError(message)


def exact(actual, expected):
    if type(actual) is not type(expected):
        return False
    if type(expected) is dict:
        return set(actual) == set(expected) and all(exact(actual[key], value) for key, value in expected.items())
    if type(expected) is list:
        return len(actual) == len(expected) and all(exact(a, b) for a, b in zip(actual, expected))
    return actual == expected


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def load_json(path):
    def pairs(items):
        result = {}
        for key, value in items:
            need(key not in result, "duplicate JSON key: " + key)
            result[key] = value
        return result

    def invalid(value):
        raise ValueError("nonfinite JSON number: " + value)

    return json.loads(Path(path).read_text(), object_pairs_hook=pairs, parse_constant=invalid)


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def fields(value, expected, name):
    need(type(value) is dict and set(value) == set(expected), name + " has unexpected fields")


def integer(value, low, high, name):
    need(type(value) is int and low <= value <= high, name + " has invalid integer/range")


def validate_values(value, protocol):
    for name in (SPI_FIELDS if protocol == "spi_echo" else UART_FIELDS):
        need(name in value, "missing observation " + name)
        item = value[name]
        if name in ("response", "command_readback", "readback"):
            if name == "response" or item is not None:
                integer(item, 0, 255, name)
        elif name in ("setup_units", "hold_units", "response_sample_units", "response_enabled"):
            need(type(item) is list and len(item) == 8, name + " must have eight entries")
            for entry in item:
                if name == "response_enabled":
                    need(type(entry) is bool, name + " entries must be bool")
                else:
                    integer(entry, 0, 10**9, name)
        else:
            need(type(item) is bool, name + " must be bool")


def validate_bundle(bundle, expected_contract_sha256):
    common = {"schema_version", "protocol", "contract", "contract_sha256", "program_sha256", "cases", "cases_sha256"}
    need(type(bundle) is dict, "bundle must be an object")
    need(set(bundle) in (common | {"rows"}, common | {"analysis", "analysis_sha256"}), "unexpected bundle fields")
    need(exact(bundle["schema_version"], 1), "unsupported bundle schema")
    contract = bundle["contract"]
    if bundle["contract_sha256"] != expected_contract_sha256 or digest(contract) != expected_contract_sha256:
        raise IdentityError("artifact contract does not match the externally requested contract SHA256")
    fields(contract, {"schema_version", "name", "protocol", "program", "commands", "timing", "model"}, "contract")
    need(exact(contract["schema_version"], 1), "unsupported contract schema")
    need(type(contract["name"]) is str and bool(contract["name"]), "missing contract name")
    protocol = contract["protocol"]
    need(protocol in ("spi_echo", "uart_rx") and bundle["protocol"] == protocol, "protocol identity mismatch")
    need(contract["model"] == "ideal_two_stage_common_phase", "unsupported timing assumptions")
    words = contract["program"]
    need(type(words) is list and 0 < len(words) <= 64, "program needs 1..64 words")
    for word in words:
        integer(word, 0, 65535, "program word")
    need(bundle["program_sha256"] == digest(words), "program digest mismatch")
    commands = list(range(256)) if contract["commands"] == "all" else contract["commands"]
    need(type(commands) is list and 0 < len(commands) <= 256, "invalid command list")
    for command in commands:
        integer(command, 0, 255, "command")
    need(len(set(commands)) == len(commands), "duplicate command")
    spi = protocol == "spi_echo"
    timing = contract["timing"]
    fields(timing, {"high_clocks", "low_clocks", "setup_clocks", "hold_clocks"} if spi else
           {"bit_period_units", "end_guard_clocks"}, "timing")
    for axis in (("high_clocks", "low_clocks") if spi else ("bit_period_units",)):
        values = timing[axis]
        need(type(values) is list and 0 < len(values) <= 256, "invalid timing axis")
        for value in values:
            integer(value, 1 if spi else 16, 256 if spi else 4096, axis)
        need(values == sorted(set(values)), "timing axis must be sorted and unique")
    if spi:
        integer(timing["setup_clocks"], 1, 64, "setup_clocks")
        integer(timing["hold_clocks"], 1, 64, "hold_clocks")
        need(len(timing["high_clocks"]) * len(timing["low_clocks"]) <= 256, "too many width pairs")
    else:
        integer(timing["end_guard_clocks"], 0, 1024, "end_guard_clocks")
    cases = bundle["cases"]
    need(type(cases) is list and bool(cases), "empty replay cases")
    need(digest(cases) == bundle["cases_sha256"], "case digest mismatch")
    if "analysis" in bundle:
        need(type(bundle["analysis"]) is dict and digest(bundle["analysis"]) == bundle["analysis_sha256"],
             "analysis digest mismatch")
    else:
        need(type(bundle["rows"]) is list and bool(bundle["rows"]) and
             all(type(row) is dict for row in bundle["rows"]), "invalid producer rows")
    ids = set()
    for case in cases:
        identity_fields = ("command", "high_clocks", "low_clocks", "phase_units") if spi else (
            "command", "bit_period_units", "start_phase_ps", "end_guard_clocks")
        allowed = {"id", "reason", "program", "expected"} | set(identity_fields)
        if spi:
            allowed |= {"required_setup_units", "required_hold_units"}
        fields(case, allowed, "case")
        need(exact(case["program"], words), "case program differs from contract")
        integer(case["command"], 0, 255, "case command")
        need(case["command"] in commands, "case command outside contract")
        need(case["reason"] in ("counterexample", "passing_control"), "invalid case reason")
        identity = {name: case[name] for name in identity_fields}
        if spi:
            for name in ("high_clocks", "low_clocks"):
                integer(case[name], 1, 256, name)
                need(case[name] in timing[name], "case width outside contract")
            integer(case["phase_units"], 0, 15, "phase_units")
            for name in ("setup", "hold"):
                need(exact(case["required_" + name + "_units"], timing[name + "_clocks"] * 16),
                     "case threshold differs from contract")
        else:
            integer(case["bit_period_units"], 16, 4096, "bit_period_units")
            integer(case["start_phase_ps"], 0, CORE_PS - 1, "start_phase_ps")
            integer(case["end_guard_clocks"], 0, 1024, "end_guard_clocks")
            need(case["bit_period_units"] in timing["bit_period_units"] and
                 case["end_guard_clocks"] == timing["end_guard_clocks"], "case waveform outside contract")
        need(type(case["id"]) is str and case["id"] == digest(identity)[:24] and case["id"] not in ids,
             "invalid or duplicate case identity")
        ids.add(case["id"])
        fields(case["expected"], SPI_FIELDS if spi else UART_FIELDS, "expected observations")
        validate_values(case["expected"], protocol)
    return bundle


def transitions(rows, keys, time_key, end, name):
    need(type(rows) is list and bool(rows), "missing " + name)
    previous_time = -1
    for row in rows:
        fields(row, keys, name)
        integer(row[time_key], 0, end, name + " timestamp")
        need(row[time_key] > previous_time, "nonmonotonic " + name)
        previous_time = row[time_key]
    need(rows[0][time_key] == 0, name + " must start at zero")


def validate_raw(contract, case, raw):
    """Check types, waveform schedule and measurements without an ISA model."""
    need(type(raw) is dict and exact(raw.get("id"), case["id"]), "measured case identity mismatch")
    protocol = contract["protocol"]
    validate_values(raw, protocol)
    if protocol == "spi_echo":
        high, low, phase = case["high_clocks"] * 16, case["low_clocks"] * 16, case["phase_units"]
        samples = [40 * 16 + phase + bit * (high + low) for bit in range(8, 16)]
        release = 40 * 16 + phase + 16 * (high + low)
        end = release + 32 * 16
        for name, value in (("response_sample_units", samples), ("cs_assert_units", 32 * 16 + phase),
                            ("cs_release_units", release), ("observation_end_units", end)):
            need(exact(raw.get(name), value), "SPI waveform measurement differs: " + name)
        trace = raw.get("miso_transitions")
        transitions(trace, {"time_units", "value", "enabled"}, "time_units", end, "MISO trace")
        previous = None
        for entry in trace:
            integer(entry["value"], 0, 1, "MISO value")
            need(type(entry["enabled"]) is bool, "MISO enable must be bool")
            current = (entry["value"], entry["enabled"])
            need(current != previous, "MISO trace contains a non-transition")
            previous = current
        setup, hold, censored, enabled, response = [], [], [], [], 0
        for sample in samples:
            before = [entry for entry in trace if entry["time_units"] <= sample][-1]
            after = next((entry["time_units"] for entry in trace if entry["time_units"] > sample), None)
            setup.append(sample - before["time_units"])
            hold.append((end if after is None else after) - sample)
            censored.append(after is None)
            enabled.append(before["enabled"])
            response = (response << 1) | before["value"]
        for name, value in (("setup_units", setup), ("hold_units", hold), ("hold_lower_bound", censored),
                            ("response_enabled", enabled), ("response", response)):
            need(exact(raw.get(name), value), "SPI trace reconstruction differs: " + name)
        need(all(not flag or duration >= case["required_hold_units"] for flag, duration in zip(censored, hold)),
             "censored hold window is too short to decide the requirement")
        violations = raw.get("ownership_violations")
        need(type(violations) is list, "invalid ownership violations")
        for entry in violations:
            fields(entry, {"time_units", "direction", "cs"}, "ownership violation")
            integer(entry["time_units"], 0, end, "ownership timestamp")
            integer(entry["direction"], 0, 15, "direction")
            need(type(entry["cs"]) is bool and bool(entry["direction"] & ~2 or
                 (entry["direction"] & 2 and entry["cs"])), "invalid ownership violation")
        need(exact(raw["ownership_ok"], not violations), "ownership flag disagrees with violations")
    else:
        for name in ("program", "command", "bit_period_units", "start_phase_ps", "end_guard_clocks"):
            need(exact(raw.get(name), case[name]), "UART measured identity differs: " + name)
        start = 32 * CORE_PS + case["start_phase_ps"]
        bit_ps = case["bit_period_units"] * UNIT_PS
        end = start + 10 * bit_ps + case["end_guard_clocks"] * CORE_PS
        need(exact(raw.get("observation_end_ps"), end), "UART observation window differs")
        pads = raw.get("pad_transitions")
        transitions(pads, {"time_ps", "pads", "rx"}, "time_ps", end, "pad trace")
        for entry in pads:
            integer(entry["pads"], 0, 15, "pads")
            integer(entry["rx"], 0, 1, "rx")
            need(entry["rx"] == (entry["pads"] & 1), "RX differs from pads")
        events = raw.get("frame_events")
        need(type(events) is list and len(events) == 10, "UART needs ten frame events")
        for index, event in enumerate(events):
            fields(event, {"time_ps", "kind", "bit_index", "value", "observed_rx"}, "frame event")
            expected = {"time_ps": start + index * bit_ps,
                        "kind": "start" if index == 0 else "stop" if index == 9 else "data",
                        "bit_index": index - 1 if 1 <= index <= 8 else None,
                        "value": 0 if index == 0 else 1 if index == 9 else (case["command"] >> (index - 1)) & 1}
            need(all(exact(event[name], value) for name, value in expected.items()), "UART frame schedule differs")
            rx = [entry["rx"] for entry in pads if entry["time_ps"] <= event["time_ps"]][-1]
            need(exact(event["observed_rx"], rx), "UART event RX differs from pad trace")
        directions = raw.get("ownership_transitions")
        transitions(directions, {"time_ps", "direction"}, "time_ps", end, "ownership trace")
        for entry in directions:
            integer(entry["direction"], 0, 15, "direction")
        violations = raw.get("ownership_violations")
        need(type(violations) is list, "invalid ownership violations")
        for entry in violations:
            fields(entry, {"time_ps", "direction"}, "ownership violation")
            integer(entry["time_ps"], 0, end, "ownership timestamp")
            integer(entry["direction"], 1, 15, "ownership direction")
        need(exact(raw["released"], directions[-1]["direction"] == 0), "release flag differs from direction")
        need(exact(raw["ownership_ok"], not violations) and
             exact(raw["ownership_ok"], all(entry["direction"] == 0 for entry in directions)), "ownership evidence differs")
        status = raw.get("final_status")
        fields(status, {"ack", "running", "event", "paused", "done", "fault", "error", "nibble"}, "final status")
        for name, value in status.items():
            integer(value, 0, 15 if name == "nibble" else 1, name)
        need(exact(raw["paused"], bool(status["paused"])) and exact(raw["fault"], bool(status["fault"])),
             "UART completion differs from final status")


def requirements(contract, case, raw):
    if contract["protocol"] == "uart_rx":
        return {"data": raw["readback"] == case["command"],
                "completion": raw["paused"] and not raw["fault"],
                "ownership": raw["ownership_ok"] and raw["released"]}
    return {"response": raw["response"] == case["command"],
            "capture": raw["command_readback"] == case["command"],
            "drive": all(raw["response_enabled"]) and raw["ownership_ok"] and raw["released"],
            "completion": raw["paused"] and not raw["fault"],
            "setup": min(raw["setup_units"]) >= case["required_setup_units"],
            "hold": min(raw["hold_units"]) >= case["required_hold_units"]}


def observation_mismatches(contract, case, raw):
    validate_raw(contract, case, raw)
    mismatches = [{"id": case["id"], "field": name, "expected": value, "actual": raw[name]}
                  for name, value in case["expected"].items() if not exact(raw[name], value)]
    verdict = requirements(contract, case, raw)
    reason = "passing_control" if all(verdict.values()) else "counterexample"
    if reason != case["reason"]:
        mismatches.append({"id": case["id"], "field": "reason", "expected": case["reason"], "actual": reason})
    return verdict, mismatches


def source_hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCES}


def verify_evidence(bundle, directory, returncode):
    metrics = load_json(directory / "rtl-metrics.json")
    need(metrics.get("suite") == SUITE and exact(metrics.get("core_period_ps"), CORE_PS) and
         exact(metrics.get("unit_ps"), UNIT_PS), "wrong replay suite or time units")
    need(metrics.get("contract_sha256") == bundle["contract_sha256"], "metrics contract identity differs")
    need("exception" not in metrics, "fixture exception: " + str(metrics.get("exception")))
    guards = metrics.get("guards_active", {})
    need(exact(guards, {"blocked_imports": list(BLOCKED_IMPORTS), "import_blocker": True,
                       "reference_constructor": True, "uart_generator": True,
                       "import_attempts": [], "execution_attempts": []}), "detachment guards absent or consulted")
    rows = metrics.get("cases")
    need(type(rows) is list and len(rows) == len(bundle["cases"]), "incomplete case coverage")
    need([row.get("id") for row in rows] == [case["id"] for case in bundle["cases"]], "case order/identity mismatch")
    mismatches = []
    for case, raw in zip(bundle["cases"], rows):
        verdict, differences = observation_mismatches(bundle["contract"], case, raw)
        need(exact(raw.get("requirements"), verdict), "recorded requirements differ from measurements")
        need(exact(raw.get("failed_requirements"), [name for name, passed in verdict.items() if not passed]),
             "recorded failed requirements differ")
        mismatches.extend(differences)
    need(exact(metrics.get("mismatches"), mismatches), "recorded mismatches differ from measurements")
    need(metrics.get("status") == ("failed" if mismatches else "passed"), "metrics completion status differs")
    xml = ET.parse(directory / "results.xml")
    tests = list(xml.iter("testcase"))
    need(len(tests) == 1 and tests[0].get("name") == SUITE and tests[0].get("classname") == MODULE,
         "XML must contain exactly the detached replay testcase")
    need(not list(xml.iter("error")) and not list(xml.iter("skipped")), "XML contains errors or skipped tests")
    need(len(list(xml.iter("failure"))) == int(bool(mismatches)), "XML verdict disagrees with observations")
    for element in xml.iter():
        for field, expected in (("tests", "1"), ("failures", str(int(bool(mismatches)))),
                                ("errors", "0"), ("skipped", "0")):
            if field in element.attrib:
                need(element.get(field) == expected, "XML aggregate count differs: " + field)
    need((returncode == 0) == (not mismatches), "simulator exit disagrees with observations")
    return rows, mismatches


def simulator(override, bin_dir):
    bundled = ROOT / "build/tools/oss-cad-suite/bin/iverilog"
    compiler = (Path(override).resolve() if override else bundled if sys.platform == "darwin" and bundled.is_file()
                else Path(shutil.which("iverilog") or ""))
    need(compiler.is_file(), "iverilog is unavailable")
    compiler = compiler.resolve()
    if bin_dir is None and sys.platform == "darwin" and compiler == bundled.resolve():
        bin_dir = str(ROOT / "build/tools/oss-cad-suite/libexec")
    if bin_dir:
        bin_dir = str(Path(bin_dir).resolve())
        need(Path(bin_dir).is_dir(), "ICARUS_BIN_DIR is unavailable")
    return compiler, bin_dir


def run_simulator(directory, compiler, bin_dir, contract_hash):
    # Make recipes interpret paths as shell text; fail closed for metacharacters.
    for value in (str(ROOT), str(directory), sys.executable, str(compiler), bin_dir or "/"):
        need(re.fullmatch(r"[A-Za-z0-9_./+\-]+", value) is not None, "unsafe path for Make recipe: " + value)
    env = {key: value for key, value in os.environ.items() if key in
           ("HOME", "TMPDIR", "TEMP", "TMP", "PATH", "SYSTEMROOT", "LANG", "LC_ALL", "USER", "LOGNAME")}
    env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), str(compiler.parent), env.get("PATH", "")))
    env.update(PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "test"))), PYTHONDONTWRITEBYTECODE="1",
               WORKFLOW_BUNDLE=str(directory / "bundle.json"), WORKFLOW_METRICS=str(directory / "rtl-metrics.json"),
               WORKFLOW_EXPECTED_CONTRACT_SHA256=contract_hash, COCOTB_RANDOM_SEED="1")
    command = ["make", "-C", str(directory), "-f", str(ROOT / "test/Makefile"), "sim",
               "HARDWARE_PROFILE=legacy-v1", "PROJECT_ROOT=" + str(ROOT), "PYTHON=" + sys.executable, "SIM=icarus",
               "COCOTB_TEST_MODULES=" + MODULE, "COCOTB_RESULTS_FILE=" + str(directory / "results.xml"),
               "SIM_BUILD=" + str(directory / "sim_build"), "CMD=" + str(compiler)]
    if bin_dir:
        command.append("ICARUS_BIN_DIR=" + bin_dir)
    with (directory / "simulation.log").open("x") as stream:
        process = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return process.wait(timeout=600)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise ValueError("simulation timed out")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--expected-contract-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iverilog")
    parser.add_argument("--icarus-bin-dir")
    args = parser.parse_args()
    directory = args.output.resolve()
    report = {"status": "failed", "reason": "input", "cases": 0, "mismatches": [],
              "simulation_invoked": False, "expected_contract_sha256": args.expected_contract_sha256,
              "scope": "functional RTL pin replay; no SDF, model execution or producer-row proof"}
    created = False
    try:
        directory.mkdir(parents=True, exist_ok=False)
        created = True
        need(re.fullmatch(r"[0-9a-f]{64}", args.expected_contract_sha256) is not None, "invalid requested SHA256")
        bundle = load_json(args.bundle)
        validate_bundle(bundle, args.expected_contract_sha256)
        write_json(directory / "bundle.json", bundle)
        report.update(contract_sha256=bundle["contract_sha256"], program_sha256=bundle["program_sha256"],
                      cases_sha256=bundle["cases_sha256"], source_hashes_before=source_hashes(), reason="runtime")
        compiler, bin_dir = simulator(args.iverilog, args.icarus_bin_dir)
        report.update(iverilog=str(compiler), icarus_bin_dir=bin_dir, python=sys.version, simulation_invoked=True)
        write_json(directory / "report.json", report)
        returncode = run_simulator(directory, compiler, bin_dir, bundle["contract_sha256"])
        report.update(simulator_returncode=returncode, source_hashes_after=source_hashes(), reason="evidence")
        need(report["source_hashes_before"] == report["source_hashes_after"], "replay source changed during simulation")
        need(not IMPORT_ATTEMPTS and IMPORT_BLOCKER in sys.meta_path, "parent import guard was consulted or removed")
        rows, mismatches = verify_evidence(bundle, directory, returncode)
        report.update(status="failed" if mismatches else "passed", reason="observation_mismatch" if mismatches else "complete",
                      cases=len(rows), mismatches=mismatches)
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError) as error:
        if isinstance(error, IdentityError):
            report["reason"] = "identity"
        report["error"] = type(error).__name__ + ": " + str(error)
    finally:
        if created:
            report["artifact_sha256"] = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                         for path in directory.iterdir() if path.is_file() and path.name != "report.json"}
            write_json(directory / "report.json", report)
    print(json.dumps({key: report[key] for key in ("status", "reason", "cases", "mismatches")}))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
