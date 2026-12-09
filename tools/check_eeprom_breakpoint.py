#!/usr/bin/env python3
"""Run the frozen source-grounded EEPROM experiment in a new build directory."""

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
    "docs/archive/peripherals/eeprom-breakpoint-plan.md", "experiments/eeprom_breakpoint.py",
    "experiments/at24_driver_source.py", "experiments/at24_driver_shim.c",
    "test/test_eeprom_breakpoint.py", "tools/check_eeprom_breakpoint.py",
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


def expected_ids():
    names = set()
    for version in ("old", "fixed"):
        for personality in ("instant", "busy"):
            names.add("fixed_{}_{}".format(version, personality))
            for delay in (0, 4096):
                names.add("paired_{}_{}_{}".format(version, personality, delay))
        names.add("normal_sleep_" + version)
    return names | {"stuck_busy_fixed", "ready_before_read_fixed",
                    "early_ack_rejected", "stale_choice_rejected"}


def run(args):
    output = args.output.resolve()
    if ROOT / "build" not in output.parents:
        raise ValueError("Use a fresh output directory below this repository's build/")
    output.mkdir(parents=True, exist_ok=False)
    report_path = output / "report.json"
    report = {
        "schema": "protocol-eeprom-breakpoint-v1", "status": "incomplete",
        "scope": "Authentic isolated Zephyr C helpers against public-pin RTL",
        "limitations": [
            "Native C plus platform shims, not a full Zephyr system or target CPU.",
            "2 ms EEPROM programming and 5 ms scheduled sleep are modeled conditions.",
            "Instant-ready mock intentionally omits EEPROM programming delay.",
            "Scripted model choice and assisted message framing, not autonomous arbitrary traffic.",
            "Digital simulation: no analog pads, SDF, jitter, metastability or physical hardware.",
            "Fixed-device baselines may expose the same bug; no detection or speed advantage claimed.",
            "A useful integration result does not prove originality or competition selection.",
        ],
    }
    write(report_path, report)
    before = source_hashes()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    for name in INPUTS:
        data = subprocess.check_output(["git", "show", revision + ":" + name], cwd=ROOT)
        if hashlib.sha256(data).hexdigest() != before[name]:
            raise ValueError("Experiment input differs from committed source: " + name)
    report.update(source_revision=revision, source_sha256=before,
                  python=sys.version.split()[0], cocotb=importlib.metadata.version("cocotb"))
    write(report_path, report)

    # Only import the source adapter after validating its frozen bytes.
    sys.path.insert(0, str(ROOT))
    from experiments.at24_driver_source import build_drivers
    source_dir = None if args.driver_source_dir is None else args.driver_source_dir.resolve()
    drivers = build_drivers(output / "drivers", source_dir=source_dir)
    driver_manifest = output / "drivers" / "manifest.json"
    if isinstance(drivers, dict):
        write(driver_manifest, drivers)
    else:
        driver_manifest = Path(drivers).resolve()
    driver_record = json.loads(driver_manifest.read_text())
    report["drivers"] = driver_record
    report["driver_manifest_sha256"] = sha(driver_manifest)
    driver_hashes = {str(path.relative_to(output)): sha(path)
                     for path in driver_manifest.parent.rglob("*") if path.is_file()}
    report["driver_artifacts_before"] = driver_hashes
    write(report_path, report)

    makefile, log, xml, metrics = [output / name for name in
                                 ("Makefile", "simulation.log", "results.xml", "metrics.json")]
    makefile.write_text("\n".join([
        "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
        "COCOTB_TEST_MODULES = test_eeprom_breakpoint",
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
    env["EEPROM_BREAKPOINT_OUTPUT"] = str(metrics)
    env["EEPROM_BREAKPOINT_DRIVERS"] = str(driver_manifest)
    env["COCOTB_RANDOM_SEED"] = "20260927"
    env["PYTHONUNBUFFERED"] = "1"
    command = ["make", "-C", str(output), "-f", str(makefile), "sim",
               "PYTHON=" + sys.executable, "COCOTB_RESULTS_FILE=" + str(xml),
               "SIM_BUILD=" + str(output / "sim_build")]
    suite = ROOT / "build/tools/oss-cad-suite"
    compiler = suite / "bin/iverilog"
    if compiler.exists():
        simulator_bin = args.icarus_bin_dir.resolve() if args.icarus_bin_dir else suite / "libexec"
        if not os.access(simulator_bin / "vvp", os.X_OK):
            raise RuntimeError("Executable vvp is required in the selected simulator directory")
        command += ["CMD=" + str(compiler), "ICARUS_BIN_DIR=" + str(simulator_bin)]
    else:
        location = shutil.which("iverilog")
        if location is None:
            raise RuntimeError("Icarus Verilog is required; see test/README.md")
        compiler = Path(location)
    report["compiler"] = {"path": str(compiler), "sha256": sha(compiler)}
    report["command"] = command
    write(report_path, report)
    started, timed_out = time.monotonic(), False
    with log.open("w") as stream:
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=900)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    observed = json.loads(metrics.read_text()) if metrics.exists() else {}
    try:
        tests = list(ET.parse(xml).iter("testcase"))
    except (OSError, ET.ParseError):
        tests = []
    xml_ok = (len(tests) == 1 and tests[0].get("name") == "eeprom_breakpoint_public_pin_gate"
              and tests[0].get("classname") == "test_eeprom_breakpoint"
              and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")))
    cases = observed.get("cases", [])
    identities = [row.get("id") for row in cases]
    cases_ok = (len(identities) == 18 and set(identities) == expected_ids()
                and all(row.get("passed") is True for row in cases))
    comparison_ids = {name for name in expected_ids() if name.startswith("paired_")}
    comparisons = observed.get("comparisons", [])
    comparison_ok = (len(comparisons) == 8
                     and {row.get("paired") for row in comparisons} == comparison_ids
                     and all(row.get("equal") is True for row in comparisons))
    artifacts = {str(path.relative_to(output)): sha(path) for path in output.rglob("*")
                 if path.is_file() and path != report_path and "sim_build" not in path.parts}
    unchanged = source_hashes() == before
    drivers_unchanged = all(artifacts.get(name) == digest for name, digest in driver_hashes.items())
    passed = (observed.get("status") == "passed" and cases_ok and comparison_ok
              and xml_ok and unchanged and drivers_unchanged and not timed_out
              and process.returncode == 0)
    report.update(status="passed" if passed else "failed", sources_unchanged=unchanged,
                  drivers_unchanged=drivers_unchanged, xml_passed=xml_ok,
                  exact_case_matrix_passed=cases_ok, baseline_comparisons_passed=comparison_ok,
                  cases=cases, comparisons=comparisons, firmware=observed.get("firmware"),
                  observations=observed, artifacts=artifacts, returncode=process.returncode,
                  timed_out=timed_out, elapsed_seconds=round(time.monotonic() - started, 3))
    write(report_path, report)
    print(json.dumps({"status": report["status"], "cases": len(cases),
                      "elapsed_seconds": report["elapsed_seconds"], "report": str(report_path)}))
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--driver-source-dir", type=Path,
                        help="Use verified local raw driver sources; never download")
    parser.add_argument("--icarus-bin-dir", type=Path,
                        help="Explicit vvp launcher directory when using the pinned CAD suite")
    args = parser.parse_args()
    try:
        return run(args)
    except Exception as exc:
        print("EEPROM breakpoint experiment failed: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
