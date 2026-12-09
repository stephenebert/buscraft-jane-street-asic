#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independently audit the robust 61-word program on the pinned routed netlist.

The unchanged native observer audits actual mapped public-pin records.  This
adapter checks mapped compile provenance separately; it never relabels gate
simulation as behavioral RTL and never changes either set of observations.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
NATIVE_AUDITOR = "fecacdbf3fac1c9e1a0ed8ede8120bdfb7c844984c06c861e660d66f4e80db47"
BENCH = "04fc8c994d013f060902aa727e69b9db2d036afd1eaec77186b99978ddac25e4"
STIMULUS = "f53093fad50e1153443ea53c2038fd9b4a1cf156b2b43ecd9c60e29abd7f4f8a"
PHYSICAL_COMMIT = "2e23f1196f7674fc398c9fd864e2e290b8e9252c"
PHYSICAL_AUDIT = "511ca7c26e98dac71dc18eeae70a673afbddd6af2cda29a53a8c1dd391f4e60a"
PDK_LICENSE = "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"
COMPILED = {
    "netlist.v": "54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30",
    "tb_gate.v": "6b5addb67ebda0ac704ab6b7cc62dcdf6110113ab37334bcd9733d0d43152fc2",
    "sg13cmos5l_stdcell.v": "b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2",
    "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
    "sg13cmos5l_io.v": "204e15c480c16215bbf3eec9edba94104924a28fb81075ed63041f907c514ff9",
}
REFERENCE = {
    "observations.json": "bc770f7273ba92be77dd05ee77837b98ba1302389955b43996891fedff4acb88",
    "matrix.json": "7961e6ed97306acb4b7fed8d542d0a09c504c74c5f3acdacf39028a3d8d62c38",
    "gate-plan.json": "e71bfe5a789c903ce5a46093219c53d3a9b5bc1525d7de17f64bfa3311d19991",
    "qualification-audit.json": "713aa3160e46e93efb6ac3bbba286a57fc6ddc886c36dc581f8df011146afc10",
    "qualification-firmware.json": "0bc7013f0f7e9257c8a86c2e36a764b62a84068c3cbf03ff15a323e36afb5f38",
}

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def read(path):
    return json.loads(Path(path).read_text())

def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded

def hash_manifest(directory, manifest):
    for name, expected in manifest.items():
        path = Path(name)
        require(not path.is_absolute() and ".." not in path.parts, "unsafe manifest path")
        require(sha(directory / path) == expected, "source/evidence changed: " + name)

def physical(directory):
    base = directory / "physical-reference"
    require(sha(base / "audit.json") == PHYSICAL_AUDIT, "wrong physical audit")
    audit, hosted = read(base / "audit.json"), read(base / "hosted.json")
    require(audit["status"] == hosted["status"] == "passed" and
            audit["tested_commit"] == hosted["tested_commit"] == PHYSICAL_COMMIT,
            "wrong physical flow/commit")
    require(hosted["physical_audit"]["sha256"] == PHYSICAL_AUDIT and
            hosted["physical_audit"]["results"] == audit, "physical receipt binding changed")
    require(audit["clock_period_ns"] == 50 and audit["pdk_and_flow"]["PDK"] == "ihp-sg13cmos5l",
            "wrong physical target or clock")
    products = [p for p in audit["layout_product_comparisons"] if p["kind"] == "netlist"]
    require(len(products) == 1 and products[0]["byte_identical"], "missing flow/submission netlist identity")
    for kind in ("flow", "submission"):
        item = products[0][kind]
        require(item["sha256"] == COMPILED["netlist.v"] and sha(ROOT / item["path"]) == item["sha256"],
                "physical netlist product changed")
    inputs = {item["path"]: item["tested_sha256"] for item in audit["inputs"]}
    require(read(base / "physical-inputs.json") == inputs, "physical input inventory changed")
    hash_manifest(ROOT, inputs)
    return inputs

def corruption_controls(cases, native, observer, old, recipe):
    controls = {}
    # Mutate independent retained copies in memory, never the raw evidence.
    def reject(name, alter):
        candidate = copy.deepcopy(cases[0])
        alter(candidate)
        try:
            native.audit_case(candidate, "ours", recipe, observer, old)
        except (ValueError, KeyError, IndexError, TypeError) as error:
            controls[name] = dict(rejected=True, reason=str(error))
        else:
            controls[name] = dict(rejected=False)
    reject("after_arm_host_write", lambda c: c["pin_rows"][1].__setitem__("ui_in", c["pin_rows"][1]["ui_in"] ^ 1))
    reject("peer_state_reseed", lambda c: c["model_at_handoff"].__setitem__("gpio", 1))
    reject("declared_phase_changed", lambda c: c["spec"].__setitem__("phase_ns", 25))
    reject("wrong_native_delivery", lambda c: c["native_final"].__setitem__("delivered", 1))
    reject("public_bus_ownership", lambda c: c["pin_rows"][1].__setitem__("output_mask", 5))
    require(all(x["rejected"] for x in controls.values()), "a negative control was accepted")
    return controls

def audit(directory, reference):
    directory, reference = Path(directory).resolve(), Path(reference).resolve()
    require(sha(HERE / "native_audit.py") == NATIVE_AUDITOR, "native observer changed")
    native = module(HERE / "native_audit.py", "independent_robust_native_observer")
    require(sha(HERE / "audit.py") == native.QUALIFICATION_AUDIT_SHA256, "qualification observer changed")
    observer = module(HERE / "audit.py", "independent_robust_wire_observer")
    # The full behavioral audit is executed only on the actual behavioral reference.
    reference_audit = native.audit(reference)
    require(reference_audit["status"] == "passed" and reference_audit["passed_cases"] == 84,
            "corrected behavioral reference no longer passes")
    for name, expected in REFERENCE.items():
        require(sha(reference / name) == expected, "wrong corrected behavioral reference: " + name)
        require(sha(directory / name) == expected, "mapped/reference evidence differs: " + name)
    require(sha(directory / "plan.json") == native.PLAN_SHA256, "frozen plan changed")
    manifest = read(directory / "source-manifest.json")
    hash_manifest(directory / "source", manifest)
    require(not any(n.startswith("src/") or n.startswith("vendor/") for n in manifest),
            "mapped source snapshot contains behavioral ASIC sources")
    ref_manifest = read(reference / "source-manifest.json")
    for name, expected in ref_manifest.items():
        if name.startswith("src/") or name == "experiments/robust_trigger/native_gate.py":
            continue
        require(manifest.get(name) == expected, "mapped fixture differs from corrected reference: " + name)
    require(manifest.get("experiments/robust_trigger/native_bench.py") == BENCH and
            manifest.get("experiments/robust_trigger/stimulus.py") == STIMULUS, "corrected fixture changed")
    for name, expected in native.ORIGINAL.items():
        require(manifest.get("experiments/mcp23017_autonomous/" + name) == expected,
                "authentic native fixture source changed")
    bench = (directory / "source/experiments/robust_trigger/native_bench.py").read_text()
    accessed = set(re.findall(r"\bdut\.([a-zA-Z_][a-zA-Z_0-9]*)", bench))
    require(accessed <= {"clk", "rst_n", "ena", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe"},
            "fixture accesses DUT internals")
    require(read(directory / "compiled-manifest.json") == COMPILED, "mapped compilation inventory changed")
    hash_manifest(directory / "compiled", COMPILED)
    require({p.name for p in (directory / "compiled").iterdir()} == set(COMPILED), "extra compiled input")
    expected_sources = ["/compiled/" + n for n in ("sg13cmos5l_stdcell.v", "sg13cmos5l_udp.v",
                        "sg13cmos5l_io.v", "netlist.v", "tb_gate.v")]
    execution = read(directory / "execution.json")
    require(execution["suite_passed"] is True and execution["returncode"] == 0 and execution["cases"] == 84,
            "mapped simulation did not complete all cases")
    require(execution["implementation"] == "routed-netlist-functional-no-sdf" and
            execution["compiled_verilog_sources"] == expected_sources and
            execution["behavioral_asic_compiled"] is False and execution["sdf_annotated"] is False,
            "mapped execution identity differs")
    require(read(directory / "finish.json") == dict(returncode=0, sources_unchanged=True),
            "mapped source preservation or runtime failed")
    make = (directory / "Makefile").read_text().splitlines()
    assignments = {line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip()
                   for line in make if "=" in line and not line.startswith("include ")}
    require(assignments["VERILOG_SOURCES"].split() == expected_sources and
            assignments["COMPILE_ARGS +"].split() == ["-g2012", "-DFUNCTIONAL", "-DSIM"] and
            assignments["COCOTB_TEST_MODULES"] == "experiments.robust_trigger.native_bench",
            "actual compile command changed")
    log = (directory / "simulation.log").read_text()
    compile_lines = [line for line in log.splitlines() if "/iverilog " in line]
    require(len(compile_lines) == 1 and all(s in compile_lines[0].split() for s in expected_sources) and
            not any("/work/src/" in line for line in compile_lines), "actual compiler invocation is not mapped-only")
    tests = list(ET.parse(directory / "results.xml").iter("testcase"))
    require(len(tests) == 1 and tests[0].get("name") == "robust_native_matrix" and
            not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")),
            "mapped test result missing or failed")
    image, command = read(directory / "image.json"), read(directory / "command.json")
    require(image["Os"] == "linux" and image["Architecture"] == "arm64" and image["Id"] in command,
            "runtime identity changed")
    require(command[command.index("--network") + 1] == "none" and "--read-only" in command and
            command[command.index("--pull") + 1] == "never", "runtime not local/offline/read-only")
    for target in ("/work", "/compiled", "/upstream"):
        mounts = [command[i+1] for i, token in enumerate(command[:-1]) if token == "--mount" and "target="+target+"," in command[i+1]]
        require(len(mounts) == 1 and mounts[0].endswith(",readonly"), "runtime input mount is not read-only: " + target)
    physical_inputs = physical(directory)
    notices = directory / "redistribution-notices"
    require(sha(notices / "LICENSE.Apache-2.0") == PDK_LICENSE, "missing complete PDK license")
    notice_manifest = read(notices / "manifest.json")
    hash_manifest(directory, notice_manifest["files"])
    for name, item in notice_manifest["models"].items():
        require(name.startswith("compiled/") and COMPILED.get(Path(name).name) == item["sha256"],
                "PDK attribution names wrong model")
    old = module(directory / "source/experiments/mcp23017_autonomous/audit.py", "independent_original_mcp_observer")
    native.native_sources(directory, manifest, old)
    cases, matrix = read(directory / "observations.json"), read(directory / "matrix.json")
    require(len(cases) == 84 and [c["spec"] for c in cases] == matrix["cases"], "changed mapped matrix")
    results = [native.audit_case(case, "ours", matrix["recipe"], observer, old) for case in cases]
    controls = corruption_controls(cases, native, observer, old, matrix["recipe"])
    artifacts = ["plan.json", "matrix.json", "gate-plan.json", "qualification-audit.json", "qualification-firmware.json",
                 "source-manifest.json", "compiled-manifest.json", "observations.json", "execution.json", "finish.json",
                 "command.json", "image.json", "Makefile", "simulation.log", "results.xml", "native/manifest.json",
                 "physical-reference/hosted.json", "physical-reference/audit.json", "physical-reference/physical-inputs.json",
                 "redistribution-notices/manifest.json"]
    return dict(schema="robust-trigger-mapped-independent-audit-v1", status="passed", cases=84,
                decoded_register_reads=sum(r["decoded_reads"] for r in results),
                whole_case_public_rows=sum(r["whole_case_pin_rows"] for r in results),
                native_public_rows=sum(r["pin_rows"] for r in results),
                byte_identical_corrected_rtl_reference=True, observations_sha256=REFERENCE["observations.json"],
                compared_reference=str(reference), netlist_sha256=COMPILED["netlist.v"],
                physical_tested_commit=PHYSICAL_COMMIT, physical_input_sha256=physical_inputs,
                behavioral_asic_compiled=False, sdf_annotated=False, physical_hardware_tested=False,
                actual_native_edge_phase_residues_ps=reference_audit["actual_native_edge_phase_residues_ps"],
                artifact_sha256={n: sha(directory / n) for n in artifacts}, auditor_sha256=sha(__file__),
                native_auditor_sha256=NATIVE_AUDITOR, controls=controls, results=results,
                limitations=["Functional mapped-cell replay uses FUNCTIONAL/SIM without SDF or extracted delays.",
                    "No analog pad, board, metastability or fabricated-silicon validation.",
                    "The prescribed prefix is replayed while the unchanged bounded MCP peer is disconnected, then connected at idle without reset.",
                    "Native C handler excerpts and explicit transport/mutex/service shims are not a running Linux kernel.",
                    "Exact equality of 84 prescribed cases is not general formal equivalence or evidence of superiority."])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--reference", type=Path, default=ROOT / "build/robust-trigger-native-ours-02")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "refusing to overwrite audit")
    report = audit(args.directory, args.reference)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "cases", "decoded_register_reads", "whole_case_public_rows")}))

if __name__ == "__main__":
    main()
