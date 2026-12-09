#!/usr/bin/env python3
"""Replay seven declared timing contracts on an explicitly supplied gate netlist.

This is functional cell-model simulation without SDF, not physical timing
verification. Every run retains fresh, isolated build artifacts under build/.
"""

import argparse
from collections import Counter
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_program_timing import (
    SOURCES, analyze, case_requirements, digest, validate_bundle, write_json,
)
from tools.check_timing_toolchain import EXPECTED

CASE_COUNTS = dict(spi_original=9, spi_reordered=16, spi_original_hold5=8,
                   spi_reordered_hold5=1, uart_original=174, uart_narrow_fix=174,
                   uart_checked_revision=56)
EXTRA_SOURCES = ("tools/check_gate_timing.py", "tools/check_timing_toolchain.py")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hashes(paths):
    return {str(path): sha256(path) for path in paths}


def backend(protocol):
    stem = "uart" if protocol == "uart_rx" else "spi"
    return stem.upper(), f"test_{stem}_timing_contract", f"{stem}_timing_witnesses_replay"


def exact_value(actual, expected):
    """JSON booleans, numbers and absent fields must not be interchangeable."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(map(exact_value, actual, expected))
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(exact_value(actual[k], v) for k, v in expected.items())
    return actual == expected


def check_evidence(bundle, xml, metrics):
    """Recheck observations independently of the simulator's reported verdict."""
    _, module, suite = backend(bundle["protocol"])
    tree = ET.parse(xml)
    tests = list(tree.iter("testcase"))
    if (len(tests) != 1 or tests[0].get("name") != suite
            or tests[0].get("classname") != module
            or any(list(tree.iter(tag)) for tag in ("failure", "error", "skipped"))):
        raise ValueError("XML does not contain exactly the expected passing test")
    for element in tree.iter():
        for field, expected in (("tests", "1"), ("failures", "0"), ("errors", "0"), ("skipped", "0")):
            if field in element.attrib and element.get(field) != expected:
                raise ValueError(f"XML misreports {field}")
    observed = json.loads(metrics.read_text())
    if (observed.get("suite") != suite or observed.get("status") != "passed"
            or observed.get("mismatches") != [] or "exception" in observed
            or not exact_value(observed.get("core_period_ns"), 50)
            or not exact_value(observed.get("units_per_core_period"), 16)):
        raise ValueError("metrics lack a clean result with the declared clock units")
    if bundle["protocol"] == "uart_rx" and not exact_value(observed.get("bit_period_unit_ps"), 3125):
        raise ValueError("UART metrics report the wrong time unit")
    records = observed.get("cases")
    if (not isinstance(records, list) or any(not isinstance(row, dict) for row in records)
            or Counter(row.get("id") for row in records) != Counter(case["id"] for case in bundle["cases"])):
        raise ValueError("metrics contain missing, duplicate or unexpected case identities")
    by_id = {row["id"]: row for row in records}
    violations = []
    for case in bundle["cases"]:
        row = by_id[case["id"]]
        for field, expected in case["expected"].items():
            if field not in row or not exact_value(row[field], expected):
                raise ValueError(f"observation mismatch: {case['id']} {field}")
        failed = [name for name, okay in case_requirements(bundle["contract"], case, row).items() if not okay]
        if bool(failed) != (case["reason"] == "counterexample"):
            raise ValueError("replayed observation does not preserve its declared requirement verdict")
        if failed:
            violations.append(dict(id=case["id"], requirements=failed))
    return dict(cases=len(records), counterexamples_reproduced=len(violations), violations=violations)


def gate_sources(netlist, pdk_root):
    models = []
    for library in ("sg13cmos5l_stdcell", "sg13cmos5l_io"):
        found = sorted((pdk_root / "ihp-sg13cmos5l/libs.ref" / library / "verilog").glob("*.v"))
        if not found:
            raise ValueError(f"no Verilog models for {library} under the explicit PDK root")
        models.extend(found)
    sources = models + [netlist, ROOT / "test/tb.v"]
    if len(set(sources)) != len(sources) or any(not path.is_file() for path in sources):
        raise ValueError("gate sources must be distinct existing files")
    # No behavioral implementation files are added by this standalone Makefile.
    if netlist in {ROOT / "src/project.v", ROOT / "src/programmable_output.v"}:
        raise ValueError("--netlist must name a mapped netlist, not a behavioral source")
    return sources


def simulator():
    bundled = ROOT / "build/tools/oss-cad-suite/bin/iverilog"
    compiler = bundled if sys.platform == "darwin" and bundled.is_file() else Path(shutil.which("iverilog") or "")
    if not compiler.is_file():
        raise ValueError("iverilog is unavailable")
    compiler = compiler.resolve()
    extra = ["CMD=" + str(compiler)]
    if sys.platform == "darwin" and compiler == bundled.resolve():
        extra.append("ICARUS_BIN_DIR=" + str(ROOT / "build/tools/oss-cad-suite/libexec"))
    return compiler, extra


def replay_gate(bundle, directory, sources, compiler, make_args, timeout=600):
    validate_bundle(bundle)
    directory.mkdir(parents=True, exist_ok=False)
    case_path, metrics, xml, log, makefile = [directory / name for name in
                                            ("cases.json", "gate-metrics.json", "results.xml", "simulation.log", "Makefile")]
    write_json(case_path, bundle)
    prefix, module, _ = backend(bundle["protocol"])
    # These paths enter Make recipes. Reject unsafe shell/Make tokens instead
    # of compiling an unintended source set or interpreting filename text.
    for path in sources + [directory, Path(sys.executable)]:
        if not re.fullmatch(r"[A-Za-z0-9_./+\-]+", str(path)):
            raise ValueError("gate replay paths must use ASCII letters, digits, _, ., /, + or -")
    makefile.write_text("\n".join([
        "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
        "COCOTB_TEST_MODULES = " + module,
        "VERILOG_SOURCES = " + " ".join(map(str, sources)),
        "COMPILE_ARGS += -g2012 -DGL_TEST -DFUNCTIONAL -DSIM",
        "include $(shell cocotb-config --makefiles)/Makefile.sim", "",
    ]))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "COCOTB_TEST_MODULES",
                "MODULE", "TOPLEVEL", "GATES", "VERILOG_SOURCES", "SIM_BUILD", "SIM",
                "COCOTB_RESULTS_FILE", "COMPILE_ARGS", "EXTRA_ARGS", "SIM_ARGS", "PLUSARGS",
                "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "PYTHONOPTIMIZE"):
        env.pop(key, None)
    env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), str(compiler.parent), env.get("PATH", "")))
    env["PYTHONPATH"] = os.pathsep.join((str(ROOT), str(ROOT / "test")))
    env["COCOTB_RANDOM_SEED"] = "20260924"
    env[prefix + "_TIMING_CASES"], env[prefix + "_TIMING_METRICS"] = str(case_path), str(metrics)
    command = ["make", "-C", str(directory), "-f", str(makefile), "sim", "PYTHON=" + sys.executable,
               "COCOTB_RESULTS_FILE=" + str(xml), "SIM_BUILD=" + str(directory / "sim_build")] + make_args
    started, timed_out = time.monotonic(), False
    with log.open("w") as stream:
        process = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    result = dict(passed=False, returncode=process.returncode, timed_out=timed_out,
                  command=command, bundle_sha256=digest(bundle), elapsed_seconds=round(time.monotonic() - started, 3))
    try:
        result.update(check_evidence(bundle, xml, metrics))
        result["passed"] = process.returncode == 0 and not timed_out
    except (OSError, ET.ParseError, ValueError, KeyError, TypeError, AttributeError) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    result["artifacts_sha256"] = hashes([path for path in
        (case_path, metrics, xml, log, makefile, directory / "sim_build/sim.vvp") if path.is_file()])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--netlist", required=True, type=Path)
    parser.add_argument("--pdk-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    netlist, pdk_root, output = (p.resolve() for p in (args.netlist, args.pdk_root, args.output))
    contracts = {name: ROOT / "examples/timing" / (name + ".json") for name in EXPECTED}
    source_paths = [ROOT / name for name in (*SOURCES, *EXTRA_SOURCES)]
    protected = source_paths + list(contracts.values()) + [netlist]
    if output in protected or pdk_root in output.parents:
        parser.error("output would overwrite an input or enter the supplied PDK")
    report = dict(schema_version=1, status="incomplete", scope="Functional mapped-netlist replay without SDF",
                  netlist=str(netlist), pdk_root=str(pdk_root), benchmarks={},
                  limitations=["No SDF annotation, extracted-delay simulation or physical timing proof",
                               "Declared ideal digital waveform cases; no jitter, metastability or pad model",
                               "Selected witnesses and passing controls, not all analyzed executions",
                               "Supplied netlist identity is hashed; this runner does not prove RTL/netlist equivalence",
                               "Counterexample contracts are expected to fail their peer requirements and reproduce those observations"])
    write_json(output, report)
    started = time.monotonic()
    try:
        sources = gate_sources(netlist, pdk_root)
        compiler, make_args = simulator()
        pdk_record = pdk_root / "ihp-sg13cmos5l/SOURCES"
        inputs = sorted(set(protected + sources + [compiler] + ([pdk_record] if pdk_record.is_file() else [])))
        report["input_sha256"] = before = hashes(inputs)
        report["compiled_verilog_sources"] = list(map(str, sources))
        report["python"] = sys.version.split()[0]
        report["cocotb"] = importlib.metadata.version("cocotb")
        report["iverilog"] = str(compiler)
        build_root = ROOT / "build"
        build_root.mkdir(exist_ok=True)
        build = Path(tempfile.mkdtemp(prefix="gate-timing-", dir=build_root))
        report["build_directory"] = str(build)
        for name, expected in EXPECTED.items():
            contract = json.loads(contracts[name].read_text())
            summary, bundle = analyze(contract)
            validate_bundle(bundle)
            if (summary["contract_satisfied"] is not expected
                    or len(bundle["cases"]) != CASE_COUNTS[name]):
                raise ValueError(f"{name}: declared benchmark verdict or witness count changed")
            print(f"{name}: replaying {len(bundle['cases'])} witnesses on the supplied gate netlist", flush=True)
            actual = replay_gate(bundle, build / name, sources, compiler, make_args)
            report["benchmarks"][name] = dict(expected_contract_satisfied=expected,
                                             contract_sha256=digest(contract), replay=actual)
            write_json(output, report)
            if not actual["passed"]:
                break
        report["inputs_unchanged"] = hashes(inputs) == before
        report["replayed_cases"] = sum(row["replay"].get("cases", 0) for row in report["benchmarks"].values())
        passed = (report["inputs_unchanged"] and set(report["benchmarks"]) == set(EXPECTED)
                  and report["replayed_cases"] == 438
                  and all(row["replay"]["passed"] for row in report["benchmarks"].values()))
        report["status"] = "passed" if passed else "failed"
    except (OSError, ValueError, KeyError, TypeError) as error:
        report.update(status="failed", error=f"{type(error).__name__}: {error}")
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    write_json(output, report)
    print(json.dumps(dict(status=report["status"], cases=report.get("replayed_cases", 0),
                          report=str(output), build=report.get("build_directory"))))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
