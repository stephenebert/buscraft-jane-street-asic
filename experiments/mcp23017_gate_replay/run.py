#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the unchanged MCP23017 application on the audited CMOS5L netlist.

Functional mapped-cell simulation only: no SDF, pads, analog or silicon claims.
Requires the saved October 1 hosted artifacts and the saved RTL reference run.
Every attempt writes a fresh directory; failures are retained.
"""

import argparse
import ast
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.check_mcp23017_effect import INPUTS, assess, dataclass_program, workload
from experiments.mcp23017_debugfs_source import build_native
from experiments.mcp23017_effect_firmware import firmware

NETLIST_SHA = "54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30"
TESTED_COMMIT = "2e23f1196f7674fc398c9fd864e2e290b8e9252c"
NETLIST = ROOT / "build/hosted-ci-retry-20261001/gds/GDS_logs/runs/wokwi/final/nl/tt_um_stephen_ebert_protocol.nl.v"
PHYSICAL_REFERENCE = ROOT / "results/hosted_ci_retry_20261001.json"
RTL_REFERENCE = ROOT / "results/mcp23017_effect_breakpoint.json"
PDK_SHA = {
    "sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v": "b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2",
    "sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
    "sg13cmos5l_io/verilog/sg13cmos5l_io.v": "204e15c480c16215bbf3eec9edba94104924a28fb81075ed63041f907c514ff9",
}
LIMITS = [
    "Functional mapped-cell simulation without SDF or extracted delays; no new physical timing proof.",
    "No analog pads, board wiring, power integrity, metastability or measured silicon validation.",
    "Same bounded native Linux excerpts/cache/scheduling shims and host-assisted framing as the RTL reference; not a full kernel or autonomous MCP23017 clone.",
    "Same fixed-phase 20 MHz core, ideal resolved digital pins, and configured modeled GPIO event; arbitrary phase and physical input latency are untested.",
    "Seventeen declared scenarios and equality to their RTL traces do not prove general RTL/netlist equivalence or debugging superiority.",
]
CHECKER_LAUNCHER_HASHES = (
    "43eb2ddeeffafbb945ad5c1632cca600ddff8b64fda4c6d01168de89e0f60a7f",
    "184e253af7d0d4c448c868199821b40257301d6d04da5d1e1bcfdca7e77df252",
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checked_file(root, item):
    path = (root / item["path"]).resolve()
    require(path.is_relative_to(ROOT), "Referenced evidence is outside this repository")
    require(sha(path) == item["sha256"], "Reference hash differs: " + str(path))
    return path


def prepare(args):
    """Read-only guards; reject an unrelated netlist, changed source or model."""
    netlist = args.netlist.resolve()
    require(netlist.is_relative_to(ROOT), "Netlist must be inside this repository")
    require(netlist not in {ROOT / "src/project.v", ROOT / "src/programmable_output.v"},
            "Behavioral RTL is not a mapped netlist")
    require(args.netlist_sha256 == NETLIST_SHA and sha(netlist) == NETLIST_SHA,
            "Expected the exact audited October 1 final netlist hash")
    physical = read(args.physical_reference)
    require(physical["status"] == "passed" and physical["tested_commit"] == TESTED_COMMIT,
            "Physical reference is not the successful October 1 build")
    audit_path = checked_file(ROOT, physical["physical_audit"])
    audit = read(audit_path)
    require(audit == physical["physical_audit"]["results"] and audit["status"] == "passed",
            "Physical audit and its reference differ")
    products = [p for p in audit["layout_product_comparisons"] if p["kind"] == "netlist"]
    require(len(products) == 1 and products[0]["byte_identical"] is True,
            "Missing final/submission netlist identity")
    product_paths = [checked_file(ROOT, products[0][kind]) for kind in ("flow", "submission")]
    require(all(sha(p) == NETLIST_SHA for p in product_paths), "Physical netlist identity differs")
    require(audit["pdk_and_flow"]["PDK"] == "ihp-sg13cmos5l" and audit["clock_period_ns"] == 50,
            "Unexpected physical target or clock")
    physical_inputs = []
    for item in audit["inputs"]:
        path = ROOT / item["path"]
        require(sha(path) == item["tested_sha256"], "Current physical input differs: " + item["path"])
        physical_inputs.append(path)
    models = [args.pdk_root.resolve() / "ihp-sg13cmos5l/libs.ref" / n for n in PDK_SHA]
    for name, model in zip(PDK_SHA, models):
        require(model.is_file(), "Required PDK model missing: " + str(model))
        require(sha(model) == PDK_SHA[name], "PDK model hash differs: " + str(model))
    compiled = models + [netlist, ROOT / "test/tb.v"]
    require(len(set(compiled)) == 5, "Duplicate compiled source")
    for path in compiled + [args.output.resolve(), Path(sys.executable)]:
        require(re.fullmatch(r"[A-Za-z0-9_./+\-]+", str(path)) is not None,
                "Make paths contain unsupported shell characters")
    rtl_record = read(args.rtl_reference)
    baseline_report = checked_file(ROOT, rtl_record["integration"]["report"])
    baseline = baseline_report.parent
    original = read(baseline_report)
    require(original["status"] == "passed", "RTL reference failed")
    require(read(baseline / "plan.json") == workload(), "Original workload changed")
    require(len(original["cases"]) == 17 and len(original["checks"]) == 469
            and all(c["passed"] for c in original["checks"]), "Unexpected RTL reference coverage")
    baseline_inputs = []
    for name, digest in original["input_sha256"].items():
        current = sha(ROOT / name)
        if name == "tools/check_mcp23017_effect.py" and current != digest:
            # The saved run predates a reviewed --icarus-bin launcher option.
            # Pin both complete files and require identical reused functions.
            require((digest, current) == CHECKER_LAUNCHER_HASHES, "Unreviewed checker difference")
            saved = baseline / "source" / name
            require(sha(saved) == digest, "Original checker snapshot differs")
            def reused_nodes(path):
                return [ast.dump(node, include_attributes=False) for node in ast.parse(path.read_text()).body
                        if isinstance(node, ast.FunctionDef) and node.name in ("workload", "assess", "dataclass_program")]
            require(reused_nodes(saved) == reused_nodes(ROOT / name), "Reused checker functions differ")
        else:
            require(current == digest, "RTL reference source differs: " + name)
    for name, digest in original["artifacts"].items():
        path = (baseline / name).resolve()
        require(path.is_relative_to(baseline) and sha(path) == digest,
                "RTL reference artifact differs: " + name)
        baseline_inputs.append(path)
    require(read(baseline / "observations.json") == original["cases"], "RTL observations differ")
    inputs = set(ROOT / name for name in INPUTS)
    inputs.update([Path(__file__).resolve(), Path(__file__).with_name("README.md"),
                   ROOT / "tools/audit_mcp23017_effect.py", args.physical_reference.resolve(),
                   args.rtl_reference.resolve(), audit_path, baseline_report])
    inputs.update(physical_inputs + product_paths + compiled + baseline_inputs)
    require(all(p.is_relative_to(ROOT) for p in inputs), "Input snapshot requires repository-local paths")
    return sorted(inputs), compiled, baseline, audit


def execute(command, output, env, timeout):
    began = time.monotonic()
    with output.open("x") as log:
        child = subprocess.Popen(command, env=env, cwd=ROOT, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        timed_out = False
        try:
            child.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            timed_out = True
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
    return dict(command=command, returncode=child.returncode, timed_out=timed_out,
                elapsed_seconds=round(time.monotonic() - began, 3), log_sha256=sha(output))


def artifacts(output):
    return {str(p.relative_to(output)): sha(p) for p in output.rglob("*")
            if p.is_file() and p.name not in ("report.json", "validation.json")
            and "__pycache__" not in p.parts}


def run(args):
    output = args.output.resolve()
    require(output.parent == ROOT / "build" and output.name.startswith("mcp23017-gate-replay-"),
            "Use a fresh build/mcp23017-gate-replay-* directory")
    audit_output = output.with_name(output.name + "-audit")
    require(not output.exists() and not audit_output.exists(), "Output or audit directory already exists")
    output.mkdir()
    report_path = output / "report.json"
    report = dict(schema="mcp23017-routed-gate-replay-v1", status="incomplete", limits=LIMITS,
                  physical_hardware_tested=False, sdf_annotated=False,
                  audit_required_for_completion=True, input_sha256={}, artifacts={}, cases=[])
    began = time.monotonic()
    write(report_path, report)
    try:
        inputs, compiled, baseline, physical_audit = prepare(args)
        before = {str(p.relative_to(ROOT)): sha(p) for p in inputs}
        report.update(input_sha256=before, compiled_verilog_sources=[str(p) for p in compiled],
                      netlist_sha256=NETLIST_SHA, baseline=str(baseline),
                      physical_tested_commit=TESTED_COMMIT,
                      physical_pdk=physical_audit["pdk_and_flow"],
                      reviewed_reference_difference=dict(path="tools/check_mcp23017_effect.py",
                          before_sha256=CHECKER_LAUNCHER_HASHES[0], current_sha256=CHECKER_LAUNCHER_HASHES[1],
                          scope="Only --icarus-bin runtime selection; reused workload, assess and dataclass_program AST-identical."),
                      source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
        for name in before:
            target = output / "source" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / name).read_bytes())
        write(output / "source_hashes.json", before)
        plan = workload()
        write(output / "plan.json", plan)
        _, manifest = build_native(args.source_dir, args.license, output / "native")
        native_before = {str(p.relative_to(output)): sha(p) for p in (output / "native").rglob("*") if p.is_file()}
        suite = ROOT / "build/tools/oss-cad-suite"
        compiler, runtime = suite / "bin/iverilog", suite / "libexec/vvp"
        report.update(plan_sha256=sha(output / "plan.json"), native_manifest=manifest,
                      firmware=dataclass_program(firmware()),
                      tools={str(p): sha(p) for p in (compiler, runtime, suite / "libexec/iverilog")},
                      versions=dict(python=sys.version, cocotb=importlib.metadata.version("cocotb")))
        version = subprocess.run([str(compiler), "-V"], text=True, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=30)
        require(version.returncode == 0, "Cannot obtain Icarus version")
        (output / "iverilog-version.txt").write_text(version.stdout)
        makefile = output / "Makefile"
        makefile.write_text("\n".join([
            "SIM=icarus", "TOPLEVEL_LANG=verilog", "TOPLEVEL=tb",
            "COCOTB_TEST_MODULES=test_mcp23017_effect_integration",
            "VERILOG_SOURCES=" + " ".join(map(str, compiled)),
            "COMPILE_ARGS += -g2012 -DFUNCTIONAL -DSIM",
            "include $(shell cocotb-config --makefiles)/Makefile.sim", ""]))
        env = os.environ.copy()
        for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "COCOTB_TEST_MODULES",
                    "MODULE", "TOPLEVEL", "GATES", "VERILOG_SOURCES", "SIM_BUILD", "SIM",
                    "COCOTB_RESULTS_FILE", "COMPILE_ARGS", "EXTRA_ARGS", "SIM_ARGS", "PLUSARGS",
                    "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "PYTHONOPTIMIZE", "PYTHONHOME"):
            env.pop(key, None)
        env.update(PATH=str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", ""),
                   PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "test"))),
                   MCP_EFFECT_OUTPUT=str(output), COCOTB_RANDOM_SEED="20261002", PYTHONDONTWRITEBYTECODE="1")
        command = ["make", "-C", str(output), "-f", str(makefile), "sim", "PYTHON=" + sys.executable,
                   "CMD=" + str(compiler), "ICARUS_BIN_DIR=" + str(runtime.parent)]
        report["command"] = command
        write(report_path, report)
        simulation = execute(command, output / "simulation.log", env, args.timeout)
        report["simulation"] = simulation
        rows = read(output / "observations.json")
        report["cases"] = rows
        checks = assess(output, rows)
        require(len(checks) == 465, "Original assertion inventory differs")
        checks.append(dict(name="complete_frozen_workload", passed=[r["spec"] for r in rows] == plan["cases"]))
        checks.append(dict(name="source_unchanged_during_run", passed=before == {name: sha(ROOT / name) for name in before}))
        checks.append(dict(name="native_artifacts_unchanged", passed=all(sha(output / name) == h for name, h in native_before.items())))
        tests = list(ET.parse(output / "results.xml").iter("testcase"))
        xml_ok = (len(tests) == 1 and tests[0].get("name") == "diagnostic_read_effect_public_pins"
                  and tests[0].get("classname") == "test_mcp23017_effect_integration"
                  and not any(tests[0].find(t) is not None for t in ("failure", "error", "skipped")))
        checks.append(dict(name="simulation_completed", passed=simulation["returncode"] == 0 and not simulation["timed_out"] and xml_ok))
        report["checks"] = checks
        comparison = []
        for row in rows:
            actual, expected = output / row["trace"], baseline / row["trace"]
            comparison.append(dict(case=row["spec"]["id"], json_equal=read(actual) == read(expected),
                                   byte_identical=actual.read_bytes() == expected.read_bytes(),
                                   actual_sha256=sha(actual), reference_sha256=sha(expected)))
        report["rtl_comparison"] = dict(observations_equal=rows == read(baseline / "observations.json"), traces=comparison)
        require(len(checks) == 469 and all(c["passed"] for c in checks), "One or more unchanged application checks failed")
        require(len(comparison) == 17 and report["rtl_comparison"]["observations_equal"]
                and all(c["json_equal"] for c in comparison), "Gate result differs from the frozen RTL reference")
        require(all(sha(Path(p)) == h for p, h in report["tools"].items()), "Simulation tools changed")
        report["status"] = "passed"
    except Exception as error:
        report.update(status="failed", error=repr(error))
    report["elapsed_seconds"] = round(time.monotonic() - began, 3)
    report["artifacts"] = artifacts(output)
    write(report_path, report)
    if report["status"] != "passed":
        print(json.dumps(dict(status="failed", error=report.get("error"), report=str(report_path))), flush=True)
        return 1

    # Keep report.json immutable while the existing independent auditor hashes it.
    validation = dict(schema="mcp23017-routed-gate-completion-v1", status="incomplete",
                      replay_report=dict(path=str(report_path.relative_to(ROOT)), sha256=sha(report_path)))
    try:
        result = execute([sys.executable, str(ROOT / "tools/audit_mcp23017_effect.py"),
                          "--experiment", str(output), "--output", str(audit_output)],
                         output / "receipt-audit.log", env, 120)
        validation["audit_command"] = result
        audit = read(audit_output / "audit.json")
        validation["audit"] = dict(path=str((audit_output / "audit.json").relative_to(ROOT)),
                                   sha256=sha(audit_output / "audit.json"), status=audit["status"],
                                   positive_checks=len(audit["positive_checks"]), mutations=len(audit["mutations"]))
        require(result["returncode"] == 0 and not result["timed_out"] and audit["status"] == "passed",
                "Existing receipt auditor failed")
        require(sha(report_path) == validation["replay_report"]["sha256"], "Replay report changed during audit")
        validation["status"] = "passed"
    except Exception as error:
        validation.update(status="failed", error=repr(error))
    write(output / "validation.json", validation)
    print(json.dumps(dict(status=validation["status"], cases=len(report["cases"]), checks=len(report["checks"]),
                          trace_bytes_identical=sum(t["byte_identical"] for t in report["rtl_comparison"]["traces"]),
                          report=str(report_path), validation=str(output / "validation.json"))), flush=True)
    return 0 if validation["status"] == "passed" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--netlist", type=Path, default=NETLIST)
    parser.add_argument("--netlist-sha256", default=NETLIST_SHA)
    parser.add_argument("--physical-reference", type=Path, default=PHYSICAL_REFERENCE)
    parser.add_argument("--rtl-reference", type=Path, default=RTL_REFERENCE)
    parser.add_argument("--pdk-root", type=Path, default=ROOT / "build/physical-closure-tools/pdk")
    parser.add_argument("--source-dir", type=Path, default=ROOT / "build/auto-regression-sources")
    parser.add_argument("--license", type=Path, default=ROOT / "build/application-search-20261002/Linux-GPL-2.0.txt")
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 3600:
        parser.error("Timeout must be between 1 and 3600 seconds")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
