#!/usr/bin/env python3
"""Replay seven bounded TMP117 ISA transactions through the unchanged RTL."""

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
    "src/programmable_output.v", "src/project.v", "test/tb.v", "test/Makefile",
    "test/test_programmable_output.py", "test/test_tmp117_isa_replay.py",
    "tools/check_tmp117_isa_replay.py", "experiments/tmp117_isa_attempt.py",
    "results/tmp117_isa_attempt.json",
)


def hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in INPUTS}


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def make_cases():
    # Only executable words are taken from the ISA experiment. Its simulated
    # pin observations and pass/fail decisions are deliberately not used.
    saved = json.loads((ROOT / "results/tmp117_isa_attempt.json").read_text())
    programs = {name: [int(word, 16) for word in saved[key]["hex_words"]]
                for name, key in (("single", "read_program"),
                                  ("dual", "dual_pointer_read_program"),
                                  ("write", "configuration_write_program"))}
    specs = [
        ("dual-temperature", "dual", [0x90, 0], True, [0, 0, 0], 0x0c81, False, 0),
        ("dual-configuration", "dual", [0x90, 1], True, [0, 0, 0], 0x2404, False, 0),
        ("single-temperature-long-scl-low", "single", [0x90, 0], True,
         [0, 0, 0], 0x0c81, False, 311000),
        ("checked-configuration-write", "write", [0x90, 1, 0x0c, 4], False,
         [0, 0, 0, 0], None, False, 0),
        ("wrong-address-releases", "single", [0x92, 0], True,
         [1, 1, 1], 0xffff, True, 0),
        ("wrong-configuration-byte-releases", "write", [0x90, 1, 0x0c, 5], False,
         [0, 0, 0, 1], None, True, 0),
        ("dual-pointer2-alias-limitation", "dual", [0x90, 2], True,
         [0, 0, 0], 0x0c81, False, 0),
    ]
    cases = []
    for name, variant, outgoing, read, acks, word, fault, stall in specs:
        expected = dict(target_acks=acks, read_word=word,
                        controller_acks=[0, 1] if read else [], fault=fault,
                        done=not fault, running=False, loader_error=False,
                        released=True, safe_open_drain=True)
        cases.append(dict(id=name, variant=variant, program=programs[variant],
                          write_bytes=outgoing, read=read, scl_half_clocks=100,
                          stall_byte=1 if stall else None, stall_clocks=stall,
                          expected=expected))
    return cases


def main():
    build = ROOT / "build/tmp117-isa-replay"
    build.mkdir(parents=True, exist_ok=True)
    output = ROOT / "results/tmp117_isa_replay.json"
    xml, metrics, log, case_path = (build / name for name in
                                  ("results.xml", "rtl-metrics.json", "simulation.log", "cases.json"))
    for path in (xml, metrics, case_path):
        path.unlink(missing_ok=True)
    shutil.rmtree(build / "sim_build", ignore_errors=True)
    write(output, {"status": "incomplete"})
    before, started = hashes(), time.monotonic()
    cases = make_cases()
    write(case_path, dict(core_period_ns=50, cases=cases))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES",
                "VERILOG_SOURCES", "SIM_BUILD", "COCOTB_RESULTS_FILE"):
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(ROOT / "test") + os.pathsep + env.get("PYTHONPATH", "")
    env["TMP117_ISA_CASES"], env["TMP117_ISA_METRICS"] = str(case_path), str(metrics)
    env["COCOTB_RANDOM_SEED"] = "20260923"
    command = ["make", "-C", str(build), "-f", str(ROOT / "test/Makefile"), "sim",
               "HARDWARE_PROFILE=legacy-v1", "PROJECT_ROOT=" + str(ROOT), "PYTHON=" + sys.executable,
               "COCOTB_TEST_MODULES=test_tmp117_isa_replay", "COCOTB_RESULTS_FILE=" + str(xml),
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
    xml_ok = (len(tests) == 1 and tests[0].get("name") == "tmp117_isa_public_pin_replay"
              and tests[0].get("classname") == "test_tmp117_isa_replay"
              and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")))
    rows = observed.get("cases", [])
    exact_ids = [row.get("id") for row in rows] == [case["id"] for case in cases]
    observations_ok = exact_ids and all(
        all(row.get(field) == expected for field, expected in case["expected"].items())
        for case, row in zip(cases, rows))
    unchanged = before == hashes()
    passed = (xml_ok and observations_ok and observed.get("status") == "passed"
              and observed.get("mismatches") == [] and unchanged
              and not timed_out and process.returncode == 0)
    report = dict(status="passed" if passed else "failed", schema_version=1,
                  scope="Independent public-loader and external-pin RTL replay of bounded I2C ISA routines",
                  contract=dict(core_hz=20000000, scl_hz=100000, sda=0, scl=1, alert=2,
                                host_actions_after_start=0, expected_values="Fixed protocol constants; no software ISA observations used",
                                inputs="Public loader requests and resolved external pins only"),
                  cases=rows, expected_cases=cases, source_sha256=before, sources_unchanged=unchanged,
                  xml_passed=xml_ok, exact_observations=observations_ok,
                  returncode=process.returncode, timed_out=timed_out,
                  limitations=["These routines return compiled words or check one compiled write; they are not a stateful TMP117",
                               "No conversion timer, ready/read-clear, ALERT, or repeated transaction service is implemented",
                               "The dual-pointer program deliberately aliases pointer2 to pointer0; this test preserves that limitation",
                               "Long SCL-low tolerance is not an autonomous conversion-timing result",
                               "Fixed synchronized digital pin timing does not prove analog I2C timing, physical fit, or originality"],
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
