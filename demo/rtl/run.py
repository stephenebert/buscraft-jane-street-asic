#!/usr/bin/env python3
"""Build and exercise the C host against RTL; preserve source-hashed results."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def source_hashes():
    sources = list(HERE.glob("*.py")) + list(HERE.glob("*.c"))
    sources += [HERE / "Makefile", HERE / "tb.v"]
    sources += [ROOT / name for name in (
        "demo/host/protocol_host.c", "demo/host/protocol_host.h",
        "demo/host/generate_program.py", "tools/protocol_program.py",
        "src/project.v", "src/programmable_output.v",
        "test/test_protocol_io.py", "test/test_programmable_output.py")]
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(sources)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "build/results.json")
    args = parser.parse_args()
    build = HERE / "build"
    build.mkdir(exist_ok=True)
    cases = ("correct", "early_completion", "bad_parity")
    for name in cases:
        (build / (name + ".json")).unlink(missing_ok=True)
    xml_path = build / "results.xml"
    xml_path.unlink(missing_ok=True)
    before = source_hashes()
    env = os.environ.copy()
    if (ROOT / ".venv/bin/cocotb-config").exists():
        env["PATH"] = str(ROOT / ".venv/bin") + os.pathsep + env["PATH"]
    env["C_HOST_REPORT_DIR"] = str(build)
    command = ["make", "-C", str(HERE), "sim", "PYTHON=" + sys.executable,
               "COCOTB_RESULTS_FILE=" + str(xml_path)]
    bundled = ROOT / "build/tools/oss-cad-suite"
    if (bundled / "bin/iverilog").exists():
        command += ["ICARUS_BIN_DIR=" + str(bundled / "libexec"),
                    "CMD=" + str(bundled / "bin/iverilog")]
    result = subprocess.run(command, env=env, check=False)
    case_reports = [json.loads((build / (name + ".json")).read_text())
                    for name in cases if (build / (name + ".json")).exists()]
    test_results = []
    if xml_path.exists():
        for test in ET.parse(xml_path).iter("testcase"):
            test_results.append({"name": test.attrib["name"],
                                 "passed": test.find("failure") is None and
                                           test.find("error") is None and
                                           test.find("skipped") is None})
    stable = source_hashes() == before
    passed = (result.returncode == 0 and stable and len(case_reports) == 3 and
              len(test_results) == 3 and all(t["passed"] for t in test_results))
    report = {"status": "passed" if passed else "failed",
              "scope": "Unmodified portable C host through top-level RTL pins; digital MCU peers.",
              "limitations": "No target MCU instructions or analog behavior are simulated; no physical hardware was used.",
              "core_hz": 20000000, "command": command,
              "source_hashes": before, "sources_stable": stable,
              "test_results": test_results, "scenarios": case_reports}
    header = build / "breakpoint_program.h"
    if header.exists():
        report["generated_program_sha256"] = hashlib.sha256(header.read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("C host / RTL validation:", report["status"], "report:", args.output)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
