#!/usr/bin/env python3
"""Independently replay compact I2C reader programs through public RTL pins."""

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
BASE_INPUTS = (
    "src/programmable_output.v", "src/project.v", "test/tb.v", "test/Makefile",
    "test/test_programmable_output.py", "test/test_tmp117_compact_replay.py",
    "tools/check_tmp117_compact_replay.py", "experiments/tmp117_isa_compact.py",
    "results/tmp117_isa_compact.json",
)


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def hashes(paths):
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in paths}


def program(document, key):
    item = document
    for part in key.split("."):
        item = item[part]
    words = [int(word, 16) for word in item["hex_words"]]
    assert 0 < len(words) <= 64
    return words


def transaction(pointer, data, *, alert_before=1, alert_after=1, acks=None,
                fault=False, pointer_stop=False, address=0x90, ack_bits=None,
                alert_latency=None, stall=0):
    ack_bits = [True, False] if ack_bits is None else ack_bits
    return dict(pointer=pointer, address=address, pointer_stop=pointer_stop,
                stall_clocks=stall,
                controller_ack_bits=ack_bits,
                expected=dict(target_acks=[0, 0, 0] if acks is None else acks,
                              read_bytes=data, controller_acks=[0 if ack else 1 for ack in ack_bits],
                              alert_before=alert_before, alert_during_read=[alert_after] * (8 * len(data)),
                              alert_after=alert_after, running=not fault, fault=fault,
                              alert_latency_clocks=alert_latency,
                              done=False, sda_released=True))


def case(name, words, transactions, initial_alert=1, fault=False, alert=1):
    return dict(id=name, program=words, transactions=transactions,
                expected=dict(initial_alert=initial_alert, running=not fault, fault=fault,
                              done=False, loader_error=False, sda_released=True,
                              alert=alert, safe_open_drain=True))


def strict_cases(words):
    # Responses/ACK decisions below are fixed contract facts. The originating
    # program report contributes only its executable words, never observations.
    return [
        case("strict-repeated-service", words,
             [transaction(0, [0x0c, 0x81]), transaction(1, [0x24, 0x04], pointer_stop=True),
              transaction(0, [0x0c, 0x81])]),
        case("strict-pointer2-rejected", words,
             [transaction(2, [0xff, 0xff], acks=[0, 1, 1], fault=True)], fault=True),
        case("strict-wrong-address-rejected", words,
             [transaction(0, [0xff, 0xff], address=0x92, acks=[1, 1, 1], fault=True)], fault=True),
        case("strict-first-byte-nack-rejected", words,
             [transaction(0, [0x0c], ack_bits=[False], fault=True)], fault=True),
        case("strict-final-byte-ack-rejected", words,
             [transaction(1, [0x24, 0x04], ack_bits=[True, True], fault=True)], fault=True),
    ]


def read_clear_cases(words):
    # This is a separate pre-armed-ready experiment, not a conversion model.
    return [
        case("read-clear-configuration-twice", words,
             [transaction(1, [0x24, 0x04], alert_before=0, alert_latency=6.5, stall=311000),
              transaction(1, [0x04, 0x04], pointer_stop=True),
              transaction(0, [0x0c, 0x04])], initial_alert=0),
        case("read-clear-temperature-consumes-ready", words,
             [transaction(0, [0x0c, 0x04], alert_before=0, alert_latency=6.5),
              transaction(1, [0x04, 0x04])], initial_alert=0),
        case("read-clear-short-read-resumes-service", words,
             [transaction(1, [0x24], alert_before=0, alert_latency=6.5, ack_bits=[False]),
              transaction(1, [0x04, 0x04])], initial_alert=0),
        case("read-clear-third-byte-request-rejected", words,
             [transaction(1, [0x24, 0x04, 0xff], alert_before=0, alert_latency=6.5,
                          ack_bits=[True, True, False], fault=True)], initial_alert=0, fault=True),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-clear-report", type=Path,
                        help="Optional separately generated pre-armed read-clear program report")
    parser.add_argument("--read-clear-key", default="program")
    args = parser.parse_args()
    inputs = list(BASE_INPUTS)
    strict_document = json.loads((ROOT / "results/tmp117_isa_compact.json").read_text())
    cases = strict_cases(program(strict_document, "program"))
    if args.read_clear_report is not None:
        report_path = args.read_clear_report.resolve()
        read_clear_document = json.loads(report_path.read_text())
        cases += read_clear_cases(program(read_clear_document, args.read_clear_key))
        inputs.append(str(report_path.relative_to(ROOT)))
        for field in ("source_sha256", "sources_sha256"):
            inputs.extend(read_clear_document.get(field, {}).keys())
    inputs = sorted(set(inputs))
    build = ROOT / "build/tmp117-compact-replay"
    build.mkdir(parents=True, exist_ok=True)
    output = ROOT / "results/tmp117_compact_replay.json"
    xml, metrics, log, case_path = (build / name for name in
                                  ("results.xml", "rtl-metrics.json", "simulation.log", "cases.json"))
    for path in (xml, metrics, case_path):
        path.unlink(missing_ok=True)
    shutil.rmtree(build / "sim_build", ignore_errors=True)
    write(output, {"status": "incomplete"})
    before, started = hashes(inputs), time.monotonic()
    write(case_path, dict(core_period_ns=50, cases=cases))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES",
                "VERILOG_SOURCES", "SIM_BUILD", "COCOTB_RESULTS_FILE"):
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(ROOT / "test") + os.pathsep + env.get("PYTHONPATH", "")
    env["TMP117_COMPACT_CASES"], env["TMP117_COMPACT_METRICS"] = str(case_path), str(metrics)
    env["COCOTB_RANDOM_SEED"] = "20260923"
    command = ["make", "-C", str(build), "-f", str(ROOT / "test/Makefile"), "sim",
               "HARDWARE_PROFILE=legacy-v1", "PROJECT_ROOT=" + str(ROOT), "PYTHON=" + sys.executable,
               "COCOTB_TEST_MODULES=test_tmp117_compact_replay", "COCOTB_RESULTS_FILE=" + str(xml),
               "SIM_BUILD=" + str(build / "sim_build")]
    bundled = ROOT / "build/tools/oss-cad-suite"
    if (bundled / "bin/iverilog").exists():
        command += ["CMD=" + str(bundled / "bin/iverilog"),
                    "ICARUS_BIN_DIR=" + str(bundled / "libexec")]
    timed_out = False
    with log.open("w") as stream:
        process = subprocess.Popen(command, env=env, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=180)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    observed = json.loads(metrics.read_text()) if metrics.exists() else {}
    try:
        tests = list(ET.parse(xml).iter("testcase"))
    except (OSError, ET.ParseError):
        tests = []
    xml_ok = (len(tests) == 1 and tests[0].get("name") == "tmp117_compact_public_pin_replay"
              and tests[0].get("classname") == "test_tmp117_compact_replay"
              and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")))
    rows = observed.get("cases", [])
    exact_ids = [row.get("id") for row in rows] == [item["id"] for item in cases]
    observations_ok = exact_ids
    for spec, actual in zip(cases, rows):
        observations_ok &= all(actual.get(field) == expected for field, expected in spec["expected"].items())
        actual_transactions = actual.get("transactions", [])
        observations_ok &= len(actual_transactions) == len(spec["transactions"])
        for tx, result in zip(spec["transactions"], actual_transactions):
            observations_ok &= all(result.get(field) == expected for field, expected in tx["expected"].items())
    unchanged = before == hashes(inputs)
    passed = (xml_ok and observations_ok and observed.get("status") == "passed"
              and observed.get("mismatches") == [] and unchanged
              and not timed_out and process.returncode == 0)
    report = dict(status="passed" if passed else "failed", schema_version=1,
                  scope="Independent public-loader and external-pin RTL replay of compact repeated-service I2C programs",
                  contract=dict(core_hz=20000000, scl_hz=100000, sda=0, scl=1, alert=2,
                                host_actions_after_start=0, expected_values="Fixed protocol constants; no software ISA observations used",
                                external_phase="Pins.cycle applies external edges at the falling core edge, 25ns before the next rising edge",
                                alert_latency="Actual external read-address ACK rise to settled rising-edge ALERT release; expected6.5 clocks within2..8"),
                  cases=rows, expected_cases=cases, source_sha256=before, sources_unchanged=unchanged,
                  xml_passed=xml_ok, exact_observations=bool(observations_ok),
                  returncode=process.returncode, timed_out=timed_out,
                  mismatches=observed.get("mismatches"), exception=observed.get("exception"),
                  limitations=["Read words are compiled literals; no autonomous conversion or runtime temperature update is implemented",
                               "The optional read-clear image begins with a pre-armed ready event and cannot generate a later one",
                               "Every tested read has a fresh pointer write; direct reads after a prior completed read are outside scope",
                               "Fixed synchronized digital pins do not establish analog I2C timing, physical fit, or originality"],
                  python=sys.version.split()[0], cocotb=importlib.metadata.version("cocotb"),
                  artifacts={str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                             for path in (xml, metrics, log, case_path) if path.exists()},
                  elapsed_seconds=round(time.monotonic() - started, 3))
    write(output, report)
    print(json.dumps(dict(status=report["status"], cases=len(rows), report=str(output),
                          elapsed_seconds=report["elapsed_seconds"])))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
