#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independently recheck fresh repair evidence and its actual reviewer runtime.

Original wire/native/lifetime decoders remain byte-identical. This module
imports no compiler, traffic generator, or simulator. Frozen generated bench,
stimulus and firmware digests bind those inputs; acceptance decodes fresh raw
observations, never compares them with a saved successful observation digest.
"""
import argparse
import copy
import hashlib
import itertools
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
HERE = "experiments/transaction_lifetime/"
ROBUST = "experiments/robust_trigger/"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


PINNED_ADAPTERS = {
    HERE + "repair_audit.py": "172a017a3a1831508f44ef1bcd9f65a85c1c2059fc8766eea5c7b1197a5ee27d",
    ROBUST + "reviewer.py": "ef05bd9593ce57e7eea96b2968440195e51cdda937874a1da8d9b5b1dc7cfc1b",
    ROBUST + "reviewer_audit.py": "a4349b19b03ddbd2ffa1788d133f4fbd968feb15e9984a6bbf88434bffef0250",
}
for name, digest in PINNED_ADAPTERS.items():
    require(sha(ROOT / name) == digest, "preserved adapter changed: " + name)
from experiments.transaction_lifetime import repair_audit as repair
from tools.retained_source_versions import CURRENT, CURRENT_COMMIT
from experiments.robust_trigger.reviewer_audit import runtime

SOURCE_PATHS = sorted(set([HERE + name for name in
    ("repair-plan.json", "repair_run.py", "program.py", "plan.json", "run.py", "audit.py",
     "repair_audit.py", "reviewer.py", "reviewer_audit.py", "viewer.py")]
    + [ROBUST + name for name in ("plan.json", "source-lock.json", "run.py", "stimulus.py", "program.py",
        "tempo_program.py", "native_gate.py", "native_bench.py", "audit.py", "native_audit.py",
        "reviewer.py", "reviewer_audit.py")]
    + ["experiments/mcp23017_autonomous/" + name for name in
        ("bench.py", "peer.py", "native.py", "shim.c", "program.py", "audit.py")]
    + ["src/project.v", "src/programmable_output.v", "test/test_programmable_output.py",
       "tools/protocol_program.py", "tools/uart_program.py", "tools/hardware_profile.py",
       "tools/retained_source_versions.py", "tools/evidence_source_policy.py", "LICENSE"]))
FROZEN = {
    "qualification": dict(cases=112, firmware="61c5682434079cb02e08fbefbb56ec9c2f72b94aec892ec11d3939d9ef3f365e",
        stimuli="e281db755fa172af13863e53e515e237a05bb47a7255acf7c8ce4ff474e77592",
        bench="2f8004017568bbd3f9ede74047abd18825ac4e62ec96e90303578657dbf11456"),
    "lifetime": dict(cases=24, firmware="8ca349d6ece1ef805c3e3525747d6a987d28747efa51d23e4b4869b0782609a9",
        stimuli="923c216d2cbb8eb0f798849662194060f27dc6388d2b7ac5793caf63cc4e6808",
        bench="556feb0fbd90af82905e1b8e83bb35bdb702e5f79a44fc8e000abdad169a3759"),
}
COMPILER_CODE = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
    "from experiments.transaction_lifetime.program import firmware;"
    "rs=json.loads(sys.argv[2]);"
    "print(json.dumps({r['id']:{'engines':[{'words':firmware(r).words}],"
    "'bits_per_word':16} for r in rs}))")


def contained(root, name):
    relative = Path(name)
    require(not relative.is_absolute() and ".." not in relative.parts, "unsafe evidence path: " + name)
    path = root / relative
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()),
            "missing or escaping evidence: " + name)
    return path


def inventory(root, exclude=()):
    result = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), "symlink in evidence: " + str(path))
        if path.is_file():
            name = path.relative_to(root).as_posix()
            if name not in exclude:
                result[name] = sha(contained(root, name))
    return result


def candidate_binding(directory):
    manifest = read(directory / "source-manifest.json")
    require(set(manifest) == set(SOURCE_PATHS), "source manifest inventory changed")
    for name, digest in manifest.items():
        require(sha(contained(directory, "source/" + name)) == digest == sha(ROOT / name),
                "source snapshot or current source changed: " + name)
    # Keep repair_audit.py and its old source lock immutable. This wrapper is a
    # new execution profile, not a claim that the archived run used these tools.
    helpers = {name: CURRENT[name] for name in
               ('tools/protocol_program.py', 'tools/uart_program.py', 'tools/hardware_profile.py')}
    preserved = {**repair.qual.PRODUCTION, **repair.PRESERVED, **repair.OBSERVERS, **helpers}
    for name, expected in preserved.items():
        require(sha(ROOT / name) == expected, "preserved/current helper source changed: " + name)
        if name in manifest:
            require(manifest[name] == expected, "preserved/current helper snapshot changed: " + name)
    for name, expected in {
        repair.CANDIDATE_PATH: repair.CANDIDATE,
        HERE + "repair-plan.json": repair.PLAN,
        HERE + "repair_run.py": repair.RUNNER,
    }.items():
        require(manifest[name] == expected == sha(ROOT / name), "candidate input changed: " + name)
    require(sha(directory / "repair-plan.json") == repair.PLAN, "run repair plan differs")
    record = read(directory / "candidate-binding.json")
    require(record["candidate_compiler"] == repair.CANDIDATE_PATH and
            record["candidate_compiler_sha256"] == repair.CANDIDATE and
            record["repair_plan_sha256"] == repair.PLAN and
            record["original_compiler"] == "experiments/robust_trigger/program.py" and
            record["original_compiler_sha256"] == repair.PRESERVED[record["original_compiler"]],
            "candidate binding metadata differs")
    require(all(manifest[name] == expected for name, expected in repair.qual.PRODUCTION.items()),
            "candidate changed hardware")
    binding = dict(repair_plan_sha256=repair.PLAN, candidate_compiler_path=repair.CANDIDATE_PATH,
        candidate_compiler_sha256=repair.CANDIDATE,
        source_manifest_sha256=sha(directory / "source-manifest.json"),
        candidate_metadata_sha256=sha(directory / "candidate-binding.json"), run_adapter_sha256=repair.RUNNER,
        source_snapshot_count=len(manifest), original_observer_sha256=repair.OBSERVERS,
        original_source_preserved=False, helper_source_commit=CURRENT_COMMIT,
        helper_sha256=helpers, historical_execution_is_current=False, manifest=manifest)
    for name, digest in PINNED_ADAPTERS.items():
        require(manifest[name] == digest, "preserved adapter snapshot changed")
    output, identity = runtime(directory)
    require(Path(output).name == directory.name, "runtime output stage differs")
    return binding, output, identity


def audit_wire(directory, stage):
    directory = Path(directory).resolve()
    require(stage in FROZEN, "unknown wire stage")
    binding, output, identity = candidate_binding(directory)
    frozen = FROZEN[stage]
    observer = repair.qual if stage == "qualification" else repair.lifetime
    require(sha(directory / "plan.json") == observer.PLAN_SHA256, "frozen wire plan changed")
    plan, execution = read(directory / "plan.json"), read(directory / "execution.json")
    require(execution["status"] == "simulation_complete" and execution["source_unchanged"] is True and
        execution["implementation"] == "ours" and execution["stage"] == stage and
        execution["cases"] == frozen["cases"] and execution["network"] == "none" and
        execution["image"] == identity["Id"] and execution["repair_plan_sha256"] == repair.PLAN and
        execution["candidate_compiler_sha256"] == repair.CANDIDATE, "wire execution identity changed")
    expected_commands = [["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
        output + "/simulation.vvp", output + "/bench.v", output + "/source/src/project.v",
        output + "/source/src/programmable_output.v"], ["/opt/oss-cad-suite/bin/vvp", output + "/simulation.vvp"]]
    require(execution["commands"] == expected_commands, "wire compiled inputs changed")
    recipes = plan["recipes"] if stage == "qualification" else [plan["scope"]["recipe"]]
    compiler = read(directory / "compiler-command.json")
    require(compiler == ["/usr/local/bin/python3", "-B", "-I", "-c", COMPILER_CODE,
                        output + "/source", json.dumps(recipes)], "copied candidate compiler invocation changed")
    for leaf in ("firmware", "stimuli"):
        require(sha(directory / (leaf + ".json")) == frozen[leaf], "frozen " + leaf + " changed")
    bench = (directory / "bench.v").read_text()
    normalized = bench.replace('"' + output + '/programs/', '"/work/programs/').replace(
        '"' + output + '/raw/', '"/work/raw/')
    require(hashlib.sha256(normalized.encode()).hexdigest() == frozen["bench"], "wire bench changed beyond output paths")
    firmware = read(directory / "firmware.json")
    repair.validate_hex(directory, firmware)
    observation = read(directory / "observations.json")
    require(observation["implementation"] == "ours", "wrong observed implementation")
    cases, recipe_map = observation["cases"], {r["id"]: r for r in recipes}
    if stage == "qualification":
        fields = repair.qual.SPEC_FIELDS
        expected = set(itertools.product(plan["prefixes"], recipe_map, plan["controller_half_period_ps"],
                                        plan["source_phase_ps"], plan["target_present"]))
    else:
        fields = ("trace", "termination", "half_period_ps", "phase_ps")
        expected = set(itertools.product(repair.TRACES, ("stop",), (5000000, 1300000), (0, 25000)))
        expected |= set(itertools.product(("short_then_unrelated", "short_then_target"), ("restart",),
                                         (5000000, 1300000), (0, 25000)))
    keys = [tuple(c["spec"][field] for field in fields) for c in cases]
    require(len(cases) == len(set(keys)) == len({c["id"] for c in cases}) == frozen["cases"] and
            set(keys) == expected, "wire matrix missing or duplicated cases")
    log = (directory / "simulation.log").read_text()
    require("MATRIX_COMPLETE" in log and all("CASE_COMPLETE " + c["id"] in log for c in cases), "wire completion missing")
    results, raw_hashes = [], {}
    for case in cases:
        raw_hashes[case["id"]] = repair.raw_case(directory, case)
        require(case["program_sha256"] == firmware[case["spec"]["recipe"]]["program_sha256"], "case firmware differs")
        if stage == "qualification":
            require(type(case["spec"]["target_present"]) is bool, "target presence is not boolean")
            result = repair.qual.audit_case(case, "ours", recipe_map[case["spec"]["recipe"]])
        else:
            result = repair.audit_lifetime_case(case)
        require(result["status"] == "passed", "functional wire case failed: " + case["id"])
        results.append(result)
    if stage == "qualification":
        corrupt = copy.deepcopy(next(c for c in cases if c["spec"]["prefix"] == "none" and
            c["spec"]["recipe"] == "mcp" and c["spec"]["target_present"]))
        repair.set_event_from(corrupt, repair.decode(corrupt["rows"])[-1]["pulses"][19]["fall_ps"])
        controls = repair.rejected_control("coherent_premature_event", lambda:
            repair.qual.audit_case(corrupt, "ours", recipe_map["mcp"]))
    else:
        corrupt = copy.deepcopy(next(c for c in cases if c["spec"]["trace"] == "short_then_unrelated"))
        repair.set_event_from(corrupt, repair.decode(corrupt["rows"])[2]["pulses"][2]["fall_ps"])
        controls = repair.rejected_control("stale_counter_event_after_short_read", lambda: repair.audit_lifetime_case(corrupt))
    latencies = [r["latency_ps"] for r in results if r.get("latency_ps") is not None]
    artifacts = ["plan.json", "repair-plan.json", "candidate-binding.json", "source-manifest.json", "compiler-command.json",
        "container-config.json", "runtime-binding.json", "runtime.json", "image.json", "bench.v", "firmware.json",
        "stimuli.json", "observations.json", "execution.json", "compile.log", "simulation.log"]
    return dict(schema="release-trigger-repair-wire-audit-v1", stage=stage, status="passed", implementation="ours",
        passed_cases=frozen["cases"], failed_cases=0, plan_sha256=observer.PLAN_SHA256,
        repair_plan_sha256=repair.PLAN, candidate_compiler_sha256=repair.CANDIDATE,
        firmware_sha256=sha(directory / "firmware.json"), source_sha256=binding["manifest"],
        program_words={rid: repair.validate_program(p) for rid, p in firmware.items()},
        latency_ps_range=[min(latencies), max(latencies)], raw_csv_sha256=raw_hashes,
        artifact_sha256={n: sha(directory / n) for n in artifacts}, cases=results, corruption_controls=controls)


def audit_native(directory, qualification=None):
    directory = Path(directory).resolve()
    binding, output, _ = candidate_binding(directory)
    require(sha(directory / "plan.json") == repair.qual.PLAN_SHA256, "native plan changed")
    plan = read(directory / "plan.json")
    qualified = directory.parent / "qualification"
    fresh = qualification if qualification is not None else audit_wire(qualified, "qualification")
    require(read(directory / "qualification-audit.json") == fresh == read(qualified / "audit.json"),
            "native qualification audit differs from fresh wires")
    require(sha(directory / "qualification-firmware.json") == FROZEN["qualification"]["firmware"] ==
            sha(qualified / "firmware.json"), "native firmware differs from qualified image")
    matrix, gate = read(directory / "matrix.json"), read(directory / "gate-plan.json")
    firmware = read(directory / "qualification-firmware.json")["mcp"]
    require(matrix["implementation"] == gate["implementation"] == "ours" and
        gate["status"] == "declared_before_execution" and gate["cases"] == 84 and
        gate["plan_sha256"] == repair.qual.PLAN_SHA256 and gate["repair_plan_sha256"] == repair.PLAN and
        gate["candidate_compiler_sha256"] == repair.CANDIDATE and gate["clock_hz"] == 20000000 and
        gate["controller_step_ps"] == 50000, "native preexecution declaration changed")
    require(gate["qualification_audit_sha256"] == sha(directory / "qualification-audit.json") and
        gate["qualification_firmware_sha256"] == FROZEN["qualification"]["firmware"] and
        matrix["program"] == firmware and gate["program_sha256"] == firmware["program_sha256"] and
        repair.validate_program(firmware) == 64, "native candidate binding changed")
    require(matrix["recipe"] == next(r for r in plan["recipes"] if r["id"] == "mcp"), "native recipe changed")
    execution = read(directory / "execution.json")
    require(execution["status"] == "simulation_complete" and execution["implementation"] == "ours" and
        execution["cases"] == 84 and execution["returncode"] == 0 and execution["suite_passed"] is True and
        read(directory / "finish.json") == dict(returncode=0, sources_unchanged=True), "native execution failed")
    sources = ["src/programmable_output.v", "src/project.v"]
    require(execution["compiled_sources"] == sources, "native compiled sources changed")
    expected_command = ["make", "-C", output, "-f", output + "/Makefile", "sim", "PYTHON=/usr/local/bin/python3",
        "COCOTB_RESULTS_FILE=" + output + "/results.xml", "SIM_BUILD=" + output + "/sim_build",
        "CMD=/opt/oss-cad-suite/bin/iverilog", "ICARUS_BIN_DIR=/opt/reviewer/icarus-bin"]
    require(execution["command"] == expected_command, "native simulator invocation changed")
    wrapper = ("`timescale 1ps/1ps\nmodule tb;\nreg clk,rst_n,ena;reg[7:0]ui_in,uio_in;wire[7:0]uo_out,uio_out,uio_oe;\n"
               "tt_um_stephen_ebert_protocol dut(.*);\nendmodule\n")
    require((directory / "tb.v").read_text() == wrapper, "native wrapper changed")
    expected_make = ["SIM=icarus", "TOPLEVEL_LANG=verilog", "TOPLEVEL=tb",
        "COCOTB_TEST_MODULES=experiments.robust_trigger.native_bench",
        "VERILOG_SOURCES=" + " ".join("/work/" + n for n in sources) + " " + output + "/tb.v",
        "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim"]
    require((directory / "Makefile").read_text().splitlines() == expected_make, "native Makefile changed")
    require(read(directory / "command.json") == dict(mode="existing_reviewer_container", argv=["/usr/local/bin/python3",
        "/work/experiments/robust_trigger/native_gate.py", "--inside", "--implementation", "ours",
        "--output", output, "--source-cache", output + "/upstream"]), "native launcher is not the declared existing container")
    tests = list(ET.parse(directory / "results.xml").iter("testcase"))
    require(len(tests) == 1 and tests[0].get("name") == "robust_native_matrix" and
        not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")), "native test did not pass")
    for name, digest in repair.native.ORIGINAL.items():
        require(binding["manifest"]["experiments/mcp23017_autonomous/" + name] == digest, "native dependency changed")
    repair.native.native_sources(directory, binding["manifest"], repair.old)
    native_manifest = read(directory / "native/manifest.json")
    for variant in repair.old.VARIANTS:
        record = native_manifest["variants"][variant]
        require(record["command"] == ["cc", "-std=c11", "-O2", "-Wall", "-Wextra",
            output + "/native/" + variant + "/shim.c", "-o", output + "/native/" + variant + "/handler"],
            "native C compiler invocation changed")
        contained(directory, "native/" + variant + "/handler")
        contained(directory, "native/" + variant + "/NOTICE.txt")
    cases = read(directory / "observations.json")
    expected = set(itertools.product(plan["prefixes"], repair.old.VARIANTS, (100, 26), (0, 25)))
    keys = [tuple(c["spec"][k] for k in ("prefix", "variant", "half_period_clocks", "phase_ns")) for c in cases]
    require(len(cases) == len(set(keys)) == len({c["spec"]["id"] for c in cases}) == 84 and set(keys) == expected and
        [c["spec"] for c in cases] == matrix["cases"], "native matrix missing or duplicated cases")
    require(all(c["spec"]["implementation"] == "ours" and c["spec"]["condition"] == "during_intfb" for c in cases),
            "native condition changed")
    results = [repair.native.audit_case(c, "ours", matrix["recipe"], repair.qual, repair.old) for c in cases]
    require(all(r["status"] == "passed" for r in results), "native functional outcome failed")
    corrupt = copy.deepcopy(next(c for c in cases if c["spec"]["variant"] == "old"))
    corrupt["native_final"]["delivered"] = 1
    next(r["payload"] for r in corrupt["native_ipc"] if r["direction"] == "request" and
        r["payload"]["kind"] == "summary")["delivered"] = 1
    controls = repair.rejected_control("coherent_wrong_native_delivery", lambda:
        repair.native.audit_case(corrupt, "ours", matrix["recipe"], repair.qual, repair.old))
    artifacts = ["plan.json", "matrix.json", "gate-plan.json", "qualification-audit.json", "qualification-firmware.json",
        "source-manifest.json", "runtime-binding.json", "container-config.json", "image.json", "runtime.json",
        "observations.json", "execution.json", "finish.json", "command.json", "tb.v", "Makefile",
        "simulation.log", "results.xml", "native/manifest.json"]
    return dict(schema="release-trigger-repair-native-audit-v1", status="passed", implementation="ours", passed_cases=84,
        failed_cases=0, firmware_words=64, source_sha256=binding["manifest"], results=results, corruption_controls=controls,
        decoded_register_reads=sum(r["decoded_reads"] for r in results),
        whole_case_public_rows=sum(r["whole_case_pin_rows"] for r in results),
        native_public_rows=sum(r["pin_rows"] for r in results),
        latency_ps_range=[min(r["trigger_to_event_ps"] for r in results), max(r["trigger_to_event_ps"] for r in results)],
        actual_native_edge_phase_residues_ps={str(p): sorted({x for r in results if r["phase_ns"] * 1000 == p
            for x in r["native_edge_phase_residues_ps"]}) for p in (0, 25000)},
        artifact_sha256={name: sha(directory / name) for name in artifacts})


def audit_release(directory):
    """Recompute acceptance from raw evidence; check an existing report if present."""
    directory = Path(directory).resolve()
    qualification = audit_wire(directory / "qualification", "qualification")
    lifetime = audit_wire(directory / "lifetime", "lifetime")
    native = audit_native(directory / "native", qualification)
    stages = {"qualification": qualification, "lifetime": lifetime, "native": native}
    for stage, fresh in stages.items():
        require(fresh["status"] == "passed" and fresh["passed_cases"] ==
                {"qualification": 112, "lifetime": 24, "native": 84}[stage] and fresh["failed_cases"] == 0,
                "full repair matrices did not pass")
        require(read(directory / stage / "audit.json") == fresh, "saved " + stage + " audit differs from fresh raw evidence")
    sources = qualification["source_sha256"]
    require(lifetime["source_sha256"] == native["source_sha256"] == sources, "stage source manifests differ")
    bindings = [read(directory / stage / "runtime-binding.json") for stage in stages]
    require(len({b["image_id"] for b in bindings}) == len({b["config_sha256"] for b in bindings}) ==
            len({str(Path(b["output_container_path"]).parent) for b in bindings}) == 1, "stage runtimes differ")
    require(read(directory / "lifetime/firmware.json")["mcp"] ==
            read(directory / "qualification/firmware.json")["mcp"], "lifetime firmware differs from native qualification")
    require(native["decoded_register_reads"] == 336 and native["actual_native_edge_phase_residues_ps"] ==
            {"0": [2], "25000": [25002]}, "native read coverage or actual phases changed")
    from experiments.transaction_lifetime.viewer import load_evidence, render
    payload = load_evidence(directory)
    page = (directory / "index.html").read_text()
    require(page == render(payload), "viewer differs from freshly decoded evidence presentation")
    receipt = read(directory / "viewer.json")
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    require(receipt == dict(schema="release-trigger-repair-viewer-v1", qualification_cases=112, lifetime_cases=24,
        native_cases=84, html_sha256=sha(directory / "index.html"),
        evidence_sha256=hashlib.sha256(encoded.encode()).hexdigest(),
        generator_sha256=sources[HERE + "viewer.py"]), "viewer receipt changed")
    report = dict(schema="release-trigger-repair-v1", status="passed", qualification_cases=112, lifetime_cases=24,
        native_cases=84, firmware_words=64, qualification_program_words=qualification["program_words"],
        decoded_register_reads=336, corruption_controls=3, source_sha256=sources,
        artifact_sha256=inventory(directory, exclude=("report.json",)),
        actual_native_edge_phase_residues_ps=native["actual_native_edge_phase_residues_ps"],
        latency_ps_range={stage: audit["latency_ps_range"] for stage, audit in stages.items()},
        outcomes=native["results"], lifetime_outcomes=lifetime["cases"],
        limitations=["Source-guided firmware repair with directed regressions; no automatic discovery claim.",
            "Digital RTL only; unchanged hardware, public loader, peer, and native handler excerpts.",
            "Native Linux code runs with explicit transport/mutex/service shims, not a running kernel.",
            "Original lifetime and reviewer evidence stays separate; no overall competitor superiority claim."])
    if (directory / "report.json").exists():
        require(read(directory / "report.json") == report, "release report differs from independently rechecked evidence")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    report = audit_release(args.directory)
    print(json.dumps({key: report[key] for key in ("status", "qualification_cases", "lifetime_cases", "native_cases")}))


if __name__ == "__main__":
    main()
