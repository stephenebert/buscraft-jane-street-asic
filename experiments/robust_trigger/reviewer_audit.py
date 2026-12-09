#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit fresh robust-trigger demos executed in an existing reviewer container.

Only the provenance adapter is new. The unchanged independent public-wire
observers verify each qualification and native case. Saved outer Docker
inspection binds the actual existing container; no fictitious nested command
or rewritten raw evidence is used.
"""
import argparse
import csv
import hashlib
import importlib.util
import itertools
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
OBSERVER_SHA = "76af838959280c82987e9ab11c2e5608d315600a65f241bc0c7e15ddfd103cba"
NATIVE_SHA = "fecacdbf3fac1c9e1a0ed8ede8120bdfb7c844984c06c861e660d66f4e80db47"
BENCH_SHA = "04fc8c994d013f060902aa727e69b9db2d036afd1eaec77186b99978ddac25e4"
QUAL_BENCH_SHA = "e26f6275a041d793e16b6b4c9707215d35cfa62b94ba3bbca65113c26931f0cb"
FIRMWARE_SHA = "0bc7013f0f7e9257c8a86c2e36a764b62a84068c3cbf03ff15a323e36afb5f38"
STIMULI_SHA = "e281db755fa172af13863e53e515e237a05bb47a7255acf7c8ce4ff474e77592"
QUAL_OBSERVATIONS_SHA = "087232728a04c189151d96400ad8753e40cabe8a9e786bdd718544b122cc2165"
NATIVE_OBSERVATIONS_SHA = "bc770f7273ba92be77dd05ee77837b98ba1302389955b43996891fedff4acb88"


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

def observers():
    require(sha(HERE / "audit.py") == OBSERVER_SHA, "qualification observer source changed")
    require(sha(HERE / "native_audit.py") == NATIVE_SHA, "native observer source changed")
    return (module(HERE / "audit.py", "reviewer_qualification_observer"),
            module(HERE / "native_audit.py", "reviewer_native_observer"))

def snapshots(directory, required):
    manifest = read(directory / "source-manifest.json")
    require(isinstance(manifest, dict) and manifest, "missing source inventory")
    for name, value in manifest.items():
        path = Path(name)
        require(not path.is_absolute() and ".." not in path.parts, "unsafe source path")
        require(sha(directory / "source" / path) == value, "source snapshot changed: " + name)
    for name, expected in required.items():
        require(manifest.get(name) == expected, "pinned implementation changed: " + name)
    return manifest

def runtime(directory):
    binding = read(directory / "runtime-binding.json")
    require(binding["mode"] == "existing_readonly_reviewer_container" and
            binding["source_container_path"] == "/work", "unknown reviewer execution mode")
    require(binding["config_sha256"] == sha(directory / "container-config.json"), "runtime config binding changed")
    output = PurePosixPath(binding["output_container_path"])
    require(output.is_absolute() and ".." not in output.parts and
            str(output).startswith("/work/build/reviewer-output/result/"), "unsafe/unbound output path")
    configs = read(directory / "container-config.json")
    require(type(configs) is list and len(configs) == 1, "ambiguous container configuration")
    config, image, identity = configs[0], read(directory / "image.json"), read(directory / "runtime.json")
    require(image["Os"] == identity["Os"] == "linux" and image["Architecture"] == identity["Architecture"] == "arm64",
            "wrong reviewer runtime platform")
    require(config["Image"] == image["Id"] == identity["Id"] == binding["image_id"] and image["Id"].startswith("sha256:"),
            "container/image/runtime identity mismatch")
    require(config["HostConfig"]["NetworkMode"] == "none" and config["HostConfig"]["ReadonlyRootfs"] is True,
            "reviewer container was not offline and read-only")
    mounts = {m["Destination"]: m for m in config["Mounts"]}
    require(mounts["/work"]["RW"] is False and mounts["/work"]["Type"] == "bind",
            "reviewer source was not a read-only bind mount")
    require(mounts["/work/build/reviewer-output"]["RW"] is True,
            "actual reviewer output was not the declared writable mount")
    protected = mounts.get("/work/build/reviewer-output/source")
    require(protected and protected["RW"] is False and protected["Source"] == mounts["/work"]["Source"],
            "nested source checkout was writable")
    return str(output), identity

def qualification_firmware(directory):
    require(sha(directory / "firmware.json") == FIRMWARE_SHA, "qualified program image changed")
    firmware = read(directory / "firmware.json")
    require(set(firmware) == {"mcp", "changed"}, "wrong recipe set")
    for rid, program in firmware.items():
        bare = {k: v for k, v in program.items() if k != "program_sha256"}
        require(hashlib.sha256(json.dumps(bare, sort_keys=True).encode()).hexdigest() == program["program_sha256"],
                "program digest mismatch")
        require(program["bits_per_word"] == 16 and len(program["engines"]) == 1, "wrong core capacity")
        words = program["engines"][0]["words"]
        require(len(words) == 61 and all(type(w) is int and 0 <= w < 65536 for w in words), "wrong 61-word program")
        require([int(x, 16) for x in (directory / "programs" / (rid + "-0.hex")).read_text().splitlines()] == words,
                "loaded program differs from qualified record")
    return firmware

def audit_qualification(directory):
    directory = Path(directory).resolve()
    observer, _ = observers()
    require(sha(directory / "plan.json") == observer.PLAN_SHA256, "frozen qualification plan changed")
    plan = read(directory / "plan.json")
    manifest = snapshots(directory, dict(observer.PRODUCTION, **{
        "experiments/robust_trigger/plan.json": observer.PLAN_SHA256}))
    output, identity = runtime(directory)
    execution = read(directory / "execution.json")
    require(execution["status"] == "simulation_complete" and execution["source_unchanged"] is True and
            execution["cases"] == 112 and execution["implementation"] == "ours" and
            execution["network"] == "none" and execution["image"] == identity["Id"], "qualification execution failed")
    expected = [["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
                 output + "/simulation.vvp", output + "/bench.v"] +
                [output + "/source/" + n for n in observer.PRODUCTION],
                ["/opt/oss-cad-suite/bin/vvp", output + "/simulation.vvp"]]
    require(execution["commands"] == expected, "qualification compiled inputs changed")
    require("MATRIX_COMPLETE" in (directory / "simulation.log").read_text(), "qualification matrix incomplete")
    bench = (directory / "bench.v").read_text()
    normalized = bench.replace('"' + output + '/programs/', '"/work/programs/').replace('"' + output + '/raw/', '"/work/raw/')
    require(hashlib.sha256(normalized.encode()).hexdigest() == QUAL_BENCH_SHA,
            "qualification bench differs beyond bound output paths")
    require(sha(directory / "stimuli.json") == STIMULI_SHA, "prescribed traffic changed")
    firmware = qualification_firmware(directory)
    observations = read(directory / "observations.json")
    require(observations["implementation"] == "ours", "wrong core observations")
    cases, recipes = observations["cases"], {r["id"]: r for r in plan["recipes"]}
    expected_matrix = set(itertools.product(plan["prefixes"], recipes, plan["controller_half_period_ps"],
                          plan["source_phase_ps"], plan["target_present"]))
    actual = [tuple(c["spec"][field] for field in observer.SPEC_FIELDS) for c in cases]
    require(len(cases) == len(set(actual)) == len({c["id"] for c in cases}) == 112 and set(actual) == expected_matrix,
            "missing/duplicated qualification case")
    results, raw_hashes = [], {}
    for case in cases:
        require(Path(case["id"]).name == case["id"], "unsafe case ID")
        path = directory / "raw" / (case["id"] + ".csv")
        with path.open() as stream:
            rows = []
            for values in csv.reader(stream):
                require(len(values) == len(observer.ROW_FIELDS), "raw CSV column mismatch")
                rows.append(dict(zip(observer.ROW_FIELDS, map(int, values))))
        require(rows == case["rows"], "raw CSV differs from JSON")
        require(case["program_sha256"] == firmware[case["spec"]["recipe"]]["program_sha256"], "per-case firmware substitution")
        require(type(case["spec"]["target_present"]) is bool, "nonboolean target presence")
        results.append(observer.audit_case(case, "ours", recipes[case["spec"]["recipe"]]))
        raw_hashes[case["id"]] = sha(path)
    require(sha(directory / "observations.json") == QUAL_OBSERVATIONS_SHA,
            "fresh qualification observations differ from preserved original matrix")
    latencies = [r["latency_ps"] for r in results if r["latency_ps"] is not None]
    artifacts = ["plan.json", "source-manifest.json", "runtime-binding.json", "container-config.json", "image.json", "runtime.json",
                 "bench.v", "firmware.json", "stimuli.json", "observations.json", "execution.json", "compile.log", "simulation.log"]
    return dict(schema="robust-trigger-reviewer-qualification-audit-v1", status="passed", implementation="ours",
                passed_cases=112, failed_cases=0, auditor_sha256=sha(__file__), observer_sha256=OBSERVER_SHA,
                plan_sha256=observer.PLAN_SHA256, firmware_sha256=sha(directory / "firmware.json"),
                observations_sha256=sha(directory / "observations.json"),
                source_manifest_sha256=sha(directory / "source-manifest.json"), bench_sha256=sha(directory / "bench.v"),
                artifact_sha256={n: sha(directory / n) for n in artifacts}, raw_csv_sha256=raw_hashes,
                program_bits={k: 976 for k in firmware}, latency_ps_range=[min(latencies), max(latencies)],
                byte_identical_original_observations=True, source_snapshot_count=len(manifest), cases=results,
                limitations=["Prescribed resolved-wire stimulus in RTL simulation; no analog, hardware, SDF or usability claim."])

def audit_native(directory):
    directory = Path(directory).resolve()
    observer, native = observers()
    output, _ = runtime(directory)
    require(sha(directory / "plan.json") == observer.PLAN_SHA256, "frozen native plan changed")
    plan = read(directory / "plan.json")
    required = dict(observer.PRODUCTION, **{
        "experiments/robust_trigger/native_bench.py": BENCH_SHA,
        "experiments/robust_trigger/plan.json": observer.PLAN_SHA256})
    required.update({"experiments/mcp23017_autonomous/" + n: value for n, value in native.ORIGINAL.items()})
    manifest = snapshots(directory, required)
    old = module(directory / "source/experiments/mcp23017_autonomous/audit.py", "reviewer_original_native_observer")
    qualification = read(directory / "qualification-audit.json")
    fresh = audit_qualification(directory / "qualification")
    require(qualification == fresh and qualification["status"] == "passed", "conditional qualification audit mismatch")
    require(sha(directory / "qualification-firmware.json") == FIRMWARE_SHA ==
            sha(directory / "qualification/firmware.json"), "native firmware differs from fresh qualification")
    matrix, gate = read(directory / "matrix.json"), read(directory / "gate-plan.json")
    require(matrix["implementation"] == gate["implementation"] == "ours" and gate["cases"] == 84 and
            gate["status"] == "declared_before_execution" and gate["plan_sha256"] == observer.PLAN_SHA256 and
            gate["clock_hz"] == 20000000 and gate["controller_step_ps"] == 50000, "native gate changed")
    require(gate["qualification_audit_sha256"] == sha(directory / "qualification-audit.json") and
            gate["qualification_firmware_sha256"] == FIRMWARE_SHA, "gate lost qualification binding")
    firmware = read(directory / "qualification-firmware.json")["mcp"]
    require(matrix["program"] == firmware and gate["program_sha256"] == firmware["program_sha256"], "native program changed")
    require(matrix["recipe"] == next(r for r in plan["recipes"] if r["id"] == "mcp"), "native recipe changed")
    execution, finish = read(directory / "execution.json"), read(directory / "finish.json")
    require(execution["status"] == "simulation_complete" and execution["implementation"] == "ours" and
            execution["cases"] == 84 and execution["returncode"] == 0 and execution["suite_passed"] is True and
            finish == dict(returncode=0, sources_unchanged=True), "native execution/source preservation failed")
    sources = ["src/programmable_output.v", "src/project.v"]
    require(execution["compiled_sources"] == sources, "native compiled inputs changed")
    wrapper = ("`timescale 1ps/1ps\nmodule tb;\nreg clk,rst_n,ena;reg[7:0]ui_in,uio_in;wire[7:0]uo_out,uio_out,uio_oe;\n"
               "tt_um_stephen_ebert_protocol dut(.*);\nendmodule\n")
    require((directory / "tb.v").read_text() == wrapper, "native wrapper adds behavior")
    make = (directory / "Makefile").read_text().splitlines()
    expected_make = ["SIM=icarus", "TOPLEVEL_LANG=verilog", "TOPLEVEL=tb",
        "COCOTB_TEST_MODULES=experiments.robust_trigger.native_bench",
        "VERILOG_SOURCES=" + " ".join("/work/" + n for n in sources) + " " + output + "/tb.v",
        "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim"]
    require(make == expected_make, "actual native compile inputs changed")
    command = read(directory / "command.json")
    require(command["mode"] == "existing_reviewer_container", "native command falsely claims nested runtime")
    argv = command["argv"]
    require(argv[0] == "/usr/local/bin/python3" and argv[1] == "/work/experiments/robust_trigger/native_gate.py" and
            "--inside" in argv and argv[argv.index("--output") + 1] == output,
            "actual native invocation changed")
    bench = (directory / "source/experiments/robust_trigger/native_bench.py").read_text()
    require(set(re.findall(r"\bdut\.([a-zA-Z_][a-zA-Z_0-9]*)", bench)) <=
            {"clk", "rst_n", "ena", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe"}, "native bench probes internals")
    tests = list(ET.parse(directory / "results.xml").iter("testcase"))
    require(len(tests) == 1 and tests[0].get("name") == "robust_native_matrix" and
            not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")), "native simulator test failed")
    native.native_sources(directory, manifest, old)
    cases = read(directory / "observations.json")
    expected = set(itertools.product(plan["prefixes"], old.VARIANTS, (100, 26), (0, 25)))
    keys = [(c["spec"]["prefix"], c["spec"]["variant"], c["spec"]["half_period_clocks"], c["spec"]["phase_ns"]) for c in cases]
    require(len(cases) == len(set(keys)) == 84 and set(keys) == expected and [c["spec"] for c in cases] == matrix["cases"],
            "native matrix missing or duplicated cases")
    require(all(c["spec"]["condition"] == "during_intfb" and c["spec"]["implementation"] == "ours" for c in cases),
            "wrong native condition")
    results = [native.audit_case(c, "ours", matrix["recipe"], observer, old) for c in cases]
    require(sha(directory / "observations.json") == NATIVE_OBSERVATIONS_SHA,
            "fresh native records differ from preserved corrected matrix")
    artifacts = ["plan.json", "matrix.json", "gate-plan.json", "qualification-audit.json", "qualification-firmware.json",
                 "source-manifest.json", "runtime-binding.json", "container-config.json", "image.json", "runtime.json",
                 "observations.json", "execution.json", "finish.json", "command.json", "tb.v", "Makefile",
                 "simulation.log", "results.xml", "native/manifest.json"]
    return dict(schema="robust-trigger-reviewer-native-audit-v1", status="passed", implementation="ours",
                passed_cases=84, failed_cases=0, decoded_register_reads=sum(r["decoded_reads"] for r in results),
                whole_case_public_rows=sum(r["whole_case_pin_rows"] for r in results),
                native_public_rows=sum(r["pin_rows"] for r in results),
                latency_ps_range=[min(r["trigger_to_event_ps"] for r in results), max(r["trigger_to_event_ps"] for r in results)],
                actual_native_edge_phase_residues_ps={str(phase): sorted({residue for r in results if r["phase_ns"]*1000 == phase
                    for residue in r["native_edge_phase_residues_ps"]}) for phase in (0, 25000)},
                auditor_sha256=sha(__file__), qualification_observer_sha256=OBSERVER_SHA, native_observer_sha256=native.ORIGINAL["audit.py"],
                native_auditor_sha256=NATIVE_SHA, artifact_sha256={n: sha(directory / n) for n in artifacts}, results=results,
                byte_identical_corrected_original_observations=True,
                limitations=["Fresh execution inside the bound existing offline/read-only reviewer container.",
                    "The prescribed resolved-wire prefix is bus-isolated from the unchanged MCP peer until idle handoff.",
                    "Authentic native handler excerpts use explicit transport/mutex/service shims, not a running Linux kernel.",
                    "No analog, SDF, manufactured hardware, human productivity or overall-superiority result."])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["qualification", "native"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "refusing to overwrite existing audit")
    report = (audit_qualification if args.kind == "qualification" else audit_native)(args.directory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "passed_cases", "failed_cases")}))

if __name__ == "__main__":
    main()
