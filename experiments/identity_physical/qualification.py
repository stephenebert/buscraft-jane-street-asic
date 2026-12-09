#!/usr/bin/env python3
"""Join completed physical and functional evidence for this isolated candidate.

This reads existing evidence. It never starts CAD, simulation or a retry.
"""

import argparse
import ast
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET


CHECKS = [
    "KLayout pin label overlapping drawing", "KLayout SG13CMOS5L DRC",
    "KLayout zero area", "KLayout Checks", "Pin check", "Boundary check",
    "Layer check", "Cell name check", "Analog pin check",
]
ROOT = Path(__file__).resolve().parents[2]
RTL = {
    "src/flex_core.v": "99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5",
    "src/flex_loader.v": "6767da25c2a206116e5a3894d1fddc0edfca32e678a60ac2886901ccc2e3e117",
    "src/flex_top.v": "5b23fa519bdc061b959e2396bd9f692ce8db9b7269a8c497ba1487e496d4192f",
}
SCHEMAS = ["buscraft-identity-full-audit-v1", "buscraft-identity-official-precheck-result-v1",
           "identity-public-regression-v1", "identity-gate-controls-v1", "identity-rtl-gate-comparison-v1"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_xml(path, names, classnames=False):
    tree = ET.parse(path)
    cases = tree.findall(".//testcase")
    actual = [(item.get("classname"), item.get("name")) for item in cases] if classnames else [item.get("name") for item in cases]
    require(actual == names,
            "Test inventory differs: " + str(path))
    require(not any(tree.findall(".//" + tag) for tag in ("failure", "error", "skipped")),
            "Failed or skipped case: " + str(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical-root", required=True, type=Path)
    parser.add_argument("--gate-root", required=True, type=Path)
    parser.add_argument("--comparison", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    require(not args.output.exists(), "Preserve the existing output; choose a new path")
    report = {"schema": "buscraft-candidate-qualification-v1", "status": "running",
              "inputs": {}, "checks": [], "limits": [
                  "Local pinned tools; not a newly executed hosted workflow.",
                  "Extracted timing uses three cell PVT corners and nominal RC with block I/O budgets.",
                  "Gate simulations are functional without SDF. No board, package or silicon measurements.",
                  "Sequence gate coverage is 16 representative frames, not the complete RTL matrix.",
                  "Qualification does not promote the candidate or migrate production adapters.",
              ]}

    def read(path):
        report["inputs"][str(path.resolve())] = sha(path)
        return json.loads(path.read_text())

    try:
        audit = read(args.physical_root / "physical-full-audit-01/report.json")
        precheck_path = args.physical_root / "physical-precheck-01"
        precheck = read(precheck_path / "report.json")
        gate_path = args.gate_root / "gate-regression"
        gates = read(gate_path / "result.json")
        controls_path = args.gate_root / "gate-controls"
        controls = read(controls_path / "result.json")
        comparison = read(args.comparison)
        require([v["schema"] for v in (audit, precheck, gates, controls, comparison)] == SCHEMAS,
                "Unexpected evidence schema")
        for name, item in [("audit", audit), ("precheck", precheck), ("gates", gates),
                           ("controls", controls), ("comparison", comparison)]:
            require(item.get("status") == "passed", name + " has not passed")
        require(audit["physical_metric_checks"] == 28 and not audit["physical_metric_errors"]
                and not audit["errors"], "Incomplete physical checks")
        require(set(audit["sections"]) == {"exports", "physical_metrics", "physical_scope", "raw_timing", "source_runtime"}
                and all(v["status"] == "passed" for v in audit["sections"].values()),
                "Physical audit section has not passed")
        require(len(audit["evidence"]) == 107 and len(audit["all_required_metrics"]) == 28,
                "Incomplete physical evidence inventory")
        for name, receipt in audit["evidence"].items():
            require(sha(name) == receipt["sha256"], "Physical evidence changed: " + name)
        report["checks"].append("28 physical checks and raw audit evidence")

        exports = audit["sections"]["exports"]["exports"]
        for kind, receipt in exports.items():
            require(sha(receipt["path"]) == receipt["sha256"], "Export changed: " + kind)
        netlist = exports["nl"]["sha256"]
        require(gates["netlist_sha256"] == controls["netlist_sha256"] ==
                comparison["netlist_sha256"] == netlist, "Mixed routed netlists")
        for kind in ("gds", "lef"):
            require(precheck["input_sha256"][exports[kind]["path"]] == exports[kind]["sha256"],
                    "Precheck used a different " + kind)
            copied = "input/" + Path(exports[kind]["path"]).name
            require(precheck["artifacts"][copied] == sha(precheck_path / copied) == exports[kind]["sha256"],
                    "Precheck input copy differs: " + kind)
        report["netlist_sha256"] = netlist
        report["checks"].append("One exact final layout and netlist across all checks")

        require(precheck["returncode"] == 0 and
                [c["name"] for c in precheck["checks"]] == CHECKS, "Incomplete official precheck")
        verify_xml(precheck_path / "tools/precheck/reports/results.xml", CHECKS)
        require(precheck["artifacts"]["tools/precheck/reports/results.xml"] ==
                sha(precheck_path / "tools/precheck/reports/results.xml"), "Precheck XML binding differs")
        for name, digest in precheck["artifacts"].items():
            require(sha(precheck_path / name) == digest, "Precheck artifact changed: " + name)
        report["checks"].append("Nine official prechecks without failure, error or skip")

        require(gates["passed"] == 11 and gates["clock_period_ps"] == 25000 and
                gates["mode"] == "gates" and gates["inputs_unchanged"], "Incomplete gate regression")
        require([(r["suite"], r["passed"]) for r in gates["runs"]] ==
                [("default", 6), ("boundary", 5)], "Gate suite inventory differs")
        runner = ROOT / "experiments/identity_regression/run.py"
        require(sha(runner) == "b4f712278d5e3cb109f863ddbf24c0de3831e8d9b7abbb937f94250bbb65b79d",
                "Frozen regression runner changed")
        expected = next(ast.literal_eval(node.value) for node in ast.parse(runner.read_text()).body
                        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "EXPECTED" for t in node.targets))
        for run in gates["runs"]:
            require(run["status"] == "passed" and run["exit_code"] == 0, "Gate suite failed")
            xml = gate_path / run["suite"] / "results.xml"
            require(sha(xml) == run["xml_sha256"], "Gate test XML changed")
            require([tuple(c) for c in run["cases"]] == expected[run["suite"]], "Recorded case inventory differs")
            verify_xml(xml, expected[run["suite"]], classnames=True)
        for root, result in ((gate_path, gates), (controls_path, controls)):
            require(len(result["source_hashes"]) == (17 if root == gate_path else 25) and
                    result["source_hashes"]["gates/candidate.v"] == netlist,
                    "Gate snapshot inventory or actual netlist binding differs")
            for name, digest in result["source_hashes"].items():
                require(sha(root / "source" / name) == digest, "Gate source changed: " + name)
        rtl = audit["sections"]["source_runtime"]["candidate_rtl_sha256"]
        require(rtl == comparison["candidate_rtl_sha256"] == RTL, "Candidate identity differs")
        for name, digest in rtl.items():
            require(gates["source_hashes"][name] == controls["source_hashes"][name] == digest,
                    "Physical and gate RTL bindings differ: " + name)
            require(sha(ROOT / name) == digest, "Working candidate changed: " + name)
        report["candidate_rtl_sha256"] = rtl
        report["checks"].append("11 unchanged public-port gate tests at 25 ns")

        require(controls["identity"] == {
            "addresses": 1284, "cases": 14, "checks": 88735, "peer_cycles": 24895,
            "uart_frames": 19, "uart_payloads": [165]}, "Identity observation inventory differs")
        require(controls["identity_corruption_detected"] is True, "Corrupt upload was not rejected")
        require(sorted((r["policy"], r["frames"]) for r in controls["reply_runs"]) ==
                [("cycle", 8), ("hold_last", 8)], "Sequence gate coverage differs")
        require(comparison["negative_control"]["rejected"] is True and
                set(comparison["comparisons"]) == {"default", "boundary", "identity", "sequence"},
                "Independent RTL/gate comparison incomplete")
        rtl_path = ROOT / "experiments/identity_regression/evidence/rtl-01"
        identity_path = ROOT / "experiments/identity_readback/evidence/run-01"
        sequence_path = ROOT / "experiments/reply_sequence/evidence/candidate40-full-01"
        required_inputs = {str((p / "result.json").resolve()) for p in
                           (rtl_path, identity_path, sequence_path, gate_path, controls_path)}
        require(set(comparison["inputs"]) == required_inputs, "Comparison input roles differ")
        for name, digest in comparison["inputs"].items():
            require(sha(name) == digest, "Compared result changed: " + name)
        for suite in ("default", "boundary"):
            for kind, folder in (("rtl", rtl_path), ("gate", gate_path)):
                require(sha(folder / suite / "tb.vcd") == comparison["comparisons"][suite][kind + "_vcd_sha256"],
                        "Compared public trace changed")
        identity_compare = comparison["comparisons"]["identity"]
        require(Path(identity_compare["rtl_uart_path"]) == identity_path / "uart-bits.txt" and
                sha(identity_path / "uart-bits.txt") == sha(controls_path / "identity-positive/uart-bits.txt") ==
                identity_compare["uart_trace_sha256"], "Compared UART capture changed")
        require(sha(sequence_path / "e0-p1-hold_last-exhaustion/trace.csv") ==
                sha(controls_path / "hold_last-busy/trace.csv") ==
                comparison["comparisons"]["sequence"]["hold_last_trace_sha256"], "Compared hold-last trace changed")
        require(sha(args.comparison.parent / "wrong-public-output.vcd") ==
                comparison["negative_control"]["altered_trace_sha256"] and
                sha(gate_path / "default/tb.vcd") == comparison["negative_control"]["source_trace_sha256"],
                "Comparison negative control changed")
        require([c["label"] for c in controls["commands"]] == [
            "identity-compile", "identity-positive", "identity-corrupt", "reply-compile",
            "cycle-isolated", "cycle-busy", "hold_last-isolated", "hold_last-busy"], "Control command inventory differs")
        for command in controls["commands"]:
            require(sha(controls_path / (command["label"] + ".log")) == command["log_sha256"] and
                    command["exit_code"] == (1 if command["label"] == "identity-corrupt" else 0),
                    "Control command result changed")
        for reply in controls["reply_runs"]:
            require(sha(controls_path / (reply["policy"] + "-busy") / "audit.json") == reply["audit_sha256"],
                    "Sequence audit changed")
        report["checks"].append("Identity, corruption, UART and 16 sequence frames matched RTL")

        tools = read(args.physical_root / "gate-tools-before-final-review.json")
        require(set(tools) == {"bin/iverilog", "bin/vvp", "libexec/iverilog", "libexec/vvp"},
                "Missing actual simulator executable inventory")
        for name, receipt in tools.items():
            require(sha(receipt["path"]) == receipt["sha256"], "Gate executable changed: " + name)
        report["checks"].append("Simulator wrappers and actual executable bytes unchanged")
        metrics = audit["all_required_metrics"]
        report["worst_setup_ns"] = min(v for k, v in metrics.items() if "timing__setup__ws__" in k)
        report["worst_hold_ns"] = min(v for k, v in metrics.items() if "timing__hold__ws__" in k)
        for name, digest in report["inputs"].items():
            require(sha(name) == digest, "Evidence receipt changed during qualification: " + name)
        report["status"] = "passed"
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        report["verifier_sha256"] = sha(__file__)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
    print(json.dumps({"status": report["status"], "output": str(args.output)}))


if __name__ == "__main__":
    main()
