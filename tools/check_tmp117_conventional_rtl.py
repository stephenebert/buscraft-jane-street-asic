#!/usr/bin/env python3
"""Run the independent full-duration pin gate for the fixed conventional target."""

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
INPUTS = ("experiments/rtl/tmp117_conventional_target.v",
          "test/test_tmp117_conventional_rtl.py", "tools/check_tmp117_conventional_rtl.py")
CASE_IDS = ["correct-idle", "correct-stalled", "faulty-double-read"]
CASE_IDS += [f"temperature-boundary-{offset:+}" for offset in (-2, -1, 0, 1, 2)]
CASE_IDS += ["configuration-boundary-tie", "conversion-during-word",
             "rejected-and-partial-writes", "short-read-and-extension",
             "parallel-setup-and-active-write-guard", "short-timer-polarity-and-dr-control",
             "final-disabled-write-immediate-enable"]


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in INPUTS}


def main():
    build = ROOT / "build/tmp117-conventional-rtl"
    build.mkdir(parents=True, exist_ok=True)
    output = ROOT / "results/tmp117_conventional_rtl.json"
    xml, metrics, log = (build / name for name in ("results.xml", "rtl-metrics.json", "simulation.log"))
    for path in (xml, metrics):
        path.unlink(missing_ok=True)
    shutil.rmtree(build / "sim_build", ignore_errors=True)
    makefile = build / "Makefile"
    makefile.write_text("\n".join([
        "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tmp117_conventional_target",
        "COCOTB_TEST_MODULES = test_tmp117_conventional_rtl",
        "VERILOG_SOURCES = " + str(ROOT / "experiments/rtl/tmp117_conventional_target.v"),
        "COMPILE_ARGS += -g2012 -Ptmp117_conventional_target.OLD_TEMP=0 -Ptmp117_conventional_target.NEW_TEMP=62336 -Ptmp117_conventional_target.CONVERSION_TICKS=310000",
        "include $(shell cocotb-config --makefiles)/Makefile.sim", "",
    ]))
    write(output, dict(status="incomplete"))
    before, started = hashes(), time.monotonic()
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES",
                "VERILOG_SOURCES", "SIM_BUILD", "COCOTB_RESULTS_FILE", "TMP117_CONVENTIONAL_ONLY_CASE"):
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(ROOT / "test") + os.pathsep + env.get("PYTHONPATH", "")
    env["TMP117_CONVENTIONAL_METRICS"] = str(metrics)
    env["COCOTB_RANDOM_SEED"] = "20260924"
    command = ["make", "-C", str(build), "-f", str(makefile), "sim",
               "PYTHON=" + sys.executable, "COCOTB_RESULTS_FILE=" + str(xml),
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
    xml_ok = (len(tests) == 1 and tests[0].get("name") == "tmp117_conventional_public_pin_gate"
              and tests[0].get("classname") == "test_tmp117_conventional_rtl"
              and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")))
    cases = observed.get("cases", [])
    exact_ids = [row.get("id") for row in cases] == CASE_IDS
    evidence_ok = exact_ids and all(row.get("evidence", {}).get("passed") is True for row in cases)
    for row in cases:
        evidence = row.get("evidence", {})
        evidence_ok &= not evidence.get("violations", [])
        evidence_ok &= ([dict(time_ns=e["time_ns"], value=e["value"]) for e in evidence.get("alerts", [])]
                        == evidence.get("expected_alerts"))
        for read in evidence.get("reads", []):
            evidence_ok &= read["actual"] == (read["expected"] >> 8 if read["short"] else read["expected"])
    unchanged = hashes() == before
    passed = (xml_ok and evidence_ok and observed.get("status") == "passed"
              and unchanged and not timed_out and process.returncode == 0)
    report = dict(schema_version=1, status="passed" if passed else "failed",
                  scope="Independent pin-level RTL gate for the ordinary fixed restricted-TMP117 comparator",
                  contract=dict(core_hz=20000000, scl_hz=100000, old_temperature=0,
                                new_temperature=0xf380, conversion_clocks=310000,
                                input_phase="External controller edges at core falling edges; consuming edge is first rising sample plus2 clocks",
                                input_sync="Two stages, then old second-stage consumed",
                                event_order="Completion precedes a coincident read; read then clears ready",
                                interface="Direct protocol pins and fixed setup ports, not the programmable chip loader"),
                  cases=cases, source_sha256=before, sources_unchanged=unchanged,
                  xml_passed=xml_ok, evidence_passed=bool(evidence_ok), returncode=process.returncode,
                  timed_out=timed_out, exception=observed.get("exception"),
                  total_core_clocks=sum(row["evidence"]["elapsed_core_clocks"] for row in cases),
                  limitations=["Restricted fixed-function comparator, not the programmable chip or complete TMP117",
                               "Twelve primary cases use one compiled old/new pair and full conversion duration",
                               "A setup-port case uses1234/abcd and65539 clocks; a separate POL/DR control uses17 clocks; neither is a chip host-loader test",
                               "Digital pin/synchronizer behavior only; no pad, analog, silicon, area or originality claim",
                               "One fixed external/core phase; no jitter or metastability model"],
                  python=sys.version.split()[0], cocotb=importlib.metadata.version("cocotb"),
                  artifacts={str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                             for path in (xml, metrics, log, makefile) if path.exists()},
                  elapsed_seconds=round(time.monotonic() - started, 3))
    write(output, report)
    print(json.dumps(dict(status=report["status"], cases=len(cases), report=str(output),
                          elapsed_seconds=report["elapsed_seconds"])))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
