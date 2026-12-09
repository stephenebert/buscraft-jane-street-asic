#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent candidate repair gate, preserving every original observer.

Qualification calls the unmodified complete 112-case auditor. Native checks
reuse its existing functional core with a new candidate provenance layer; no
whitelist or source lock in an original auditor is weakened. Lifetime decoding
is copied from the earlier independent observer and generalized only for the
frozen two rates, phases, and STOP/repeated-START termination matrix.

No compiler, stimulus generator or simulator is imported. Three corruption
controls operate only on in-memory copies, one per stage. Hypothesis discovery
was source-guided, not automatic; this is a bounded firmware repair gate.
"""
import argparse
import copy
import csv
import hashlib
import importlib.util
import itertools
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN = "580b3d0648062581a113ee57a525e8ce20447e0d99f9bf287700581f7de28abb"
CANDIDATE_PATH = "experiments/transaction_lifetime/program.py"
CANDIDATE = "44afae9333b29252052ca53b70657fc6bf75f0590a18265cf82bba3f61d39bee"
OBSERVERS = {
    "experiments/robust_trigger/audit.py": "76af838959280c82987e9ab11c2e5608d315600a65f241bc0c7e15ddfd103cba",
    "experiments/robust_trigger/native_audit.py": "fecacdbf3fac1c9e1a0ed8ede8120bdfb7c844984c06c861e660d66f4e80db47",
    "experiments/transaction_lifetime/audit.py": "22f8dff77bff4a711a8bd8e058acd7a1f5836bd0c7263d1ea1d09d1365c63127",
    "experiments/mcp23017_autonomous/audit.py": "ad00611d9d53164c9ce8e931b2cde5b9081d5a40c6b9e3515b3c11c4a4017979",
}
PRESERVED = {
    "experiments/robust_trigger/program.py": "1d21251834313cff74a41af0066395ca858efffee79c8f062fdcd9ca855f032c",
    "experiments/robust_trigger/run.py": "6b4d3f4565414b918eb0befa73ad5c94f1902a92a9b88a7d5973cad930f09df8",
    "experiments/robust_trigger/stimulus.py": "f53093fad50e1153443ea53c2038fd9b4a1cf156b2b43ecd9c60e29abd7f4f8a",
    "tools/protocol_program.py": "34f2ccd64301666c9edc547b50023127f4a7ea2cdf6b378d28c0d5195b160c56",
    "test/test_programmable_output.py": "8cbcb2ce30e0adc11169c13f26fe96317df033ac67530716dfc3e5308b0346b6",
    "tools/uart_program.py": "17ea53e92102eb2ea312ca3022d5b11db229e1e68b20dde2fb0e62e954cfcb64",
    "experiments/robust_trigger/native_bench.py": "04fc8c994d013f060902aa727e69b9db2d036afd1eaec77186b99978ddac25e4",
    "experiments/robust_trigger/native_gate.py": "79302dbd236e073a7277977cafc29f9f83b14a9f3e5e2aa8d50c3afa656686fe",
    "experiments/mcp23017_autonomous/bench.py": "acb12aed574a870b14d7d65e075960fb9d25e7d93869fbf9121b9e1bef4d27f2",
    "experiments/mcp23017_autonomous/program.py": "4d28b417b0fbfe0303ddb3e79941c7cbc798640c571ebde2bbae0a4a2ee5e107",
    "experiments/transaction_lifetime/run.py": "7380cdfcdb903a71dca3376dd90ebbbb194f86cf1d50f2fa9f9117fb77d150b0",
}
RUNNER = "8dba99718076f462b87664cfe30366bbda65c5422ae440da14886518ca33350e"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def load_observer(path):
    require(sha(ROOT / path) == OBSERVERS[path], "original observer changed: " + path)
    spec = importlib.util.spec_from_file_location("repair_" + path.replace("/", "_"), ROOT / path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


qual = load_observer("experiments/robust_trigger/audit.py")
native = load_observer("experiments/robust_trigger/native_audit.py")
lifetime = load_observer("experiments/transaction_lifetime/audit.py")
old = load_observer("experiments/mcp23017_autonomous/audit.py")
TRACES, ROW_FIELDS = lifetime.TRACES, lifetime.ROW_FIELDS
decode = lifetime.decode


def lifetime_frames(trace, termination):
    frames = lifetime.expected_frames(trace)
    if termination == "restart":
        frames[1]["terminated_by"] = "restart"
    return frames


def audit_lifetime_case(case):
    implementation = "ours"
    rows, spec = case["rows"], case["spec"]
    trace = spec["trace"]
    require(trace in TRACES, "unknown lifetime trace")
    termination = spec["termination"]
    require(termination == "stop" or (termination == "restart" and trace in ("short_then_unrelated", "short_then_target")), "undeclared termination")
    expected_id = f"{trace}-{termination}-h{spec['half_period_ps']}-p{spec['phase_ps']}"
    require(case["id"] == spec["id"] == expected_id, "case identity changed")
    require(spec["recipe"] == "mcp" and spec["half_period_ps"] in (5000000, 1300000) and spec["phase_ps"] in (0, 25000),
            "undeclared recipe/cadence/phase")
    require(rows and rows[0]["t_ps"] == 0 and all(type(r["t_ps"]) is int for r in rows), "trace lacks arming boundary")
    require(all(a["t_ps"] < b["t_ps"] for a, b in zip(rows, rows[1:])), "timestamps not increasing")
    require(rows[0]["sda"] == rows[0]["scl"] == rows[0]["irq_n"] == 1 and rows[0]["event"] == 0,
            "initial bus/event state changed")
    host = rows[0]["host"], rows[0]["ui_in"]
    for r in rows:
        require(all(type(r[f]) is int and r[f] in (0, 1) for f in ("sda", "scl", "event", "irq_n", "rst_n", "ena")),
                "nonbinary pin")
        require(all(type(r[f]) is int and 0 <= r[f] <= 255 for f in
                    ("ui_in", "uio_in", "uo_out", "uio_out", "uio_oe")), "invalid port")
        require(r["rst_n"] == r["ena"] == 1 and (r["host"], r["ui_in"]) == host, "host/reset/enable changed")
        require(r["output_mask"] == 4 and 0 <= r["output_value"] <= 15, "protocol bus driven or event ownership missing")
        require(r["stimulus_drive"] in (8, 9, 10, 11) and r["sda"] == r["stimulus_drive"] & 1 and
                r["scl"] == (r["stimulus_drive"] >> 1) & 1, "bus resolution changed")
        require(r["event"] == (r["output_value"] >> 2) & 1 and r["irq_n"] == 1, "public output binding changed")
        resolved = r["sda"] | r["scl"] << 1 | r["event"] << 2 | r["irq_n"] << 3
        if implementation == "ours":
            require(r["uio_in"] == resolved << 4 | r["host"] and r["uio_oe"] == 0x48 and
                    r["output_value"] == r["uio_out"] >> 4, "our raw port binding changed")
            require(r["uo_out"] & 0xF0 == 0x10, "our engine halted, faulted, paused or signaled loader error")
        else:
            require(implementation == "tempo" and r["uio_in"] == resolved and r["host"] == r["ui_in"] and
                    r["uio_oe"] == 4 and r["uio_out"] & 15 == r["output_value"], "Tempo port binding changed")
            require(r["uo_out"] & 128 == 0, "Tempo public fault flag asserted")
    frames = decode(rows)
    observed = [{k: f[k] for k in ("bytes", "acks", "terminated_by")} for f in frames]
    require(observed == lifetime_frames(trace, termination), "decoded framing/address/payload/ACK differs from frozen trace")
    half = spec["half_period_ps"]
    require(frames[0]["begin_ps"] == 20000001 + spec["phase_ps"], "first START timing changed")
    for i, frame in enumerate(frames):
        require(frame["pulses"][0]["rise_ps"] - frame["begin_ps"] == 2 * half, "START hold/cadence changed")
        for j, pulse in enumerate(frame["pulses"]):
            require(pulse["fall_ps"] - pulse["rise_ps"] == half, "SCL high time changed")
            if j:
                require(pulse["rise_ps"] - frame["pulses"][j - 1]["fall_ps"] == half, "SCL low time changed")
        require(frame["end_ps"] - frame["pulses"][-1]["fall_ps"] == 2 * half, "START/STOP setup cadence changed")
        if i:
            previous = frames[i - 1]
            require(frame["begin_ps"] - previous["end_ps"] ==
                    (0 if previous["terminated_by"] == "restart" else 5 * half), "inter-frame spacing changed")
    require(rows[-1]["t_ps"] - frames[-1]["end_ps"] == 11 * half + 1 and
            rows[-1]["sda"] == rows[-1]["scl"] == 1, "final idle observation changed")
    rises = [b["t_ps"] for a, b in zip(rows, rows[1:]) if a["event"] == 0 and b["event"] == 1]
    falls = [b["t_ps"] for a, b in zip(rows, rows[1:]) if a["event"] == 1 and b["event"] == 0]
    should_fire = trace in ("full_target", "short_then_target")
    window, latency = None, None
    if should_fire:
        pulses = frames[-1]["pulses"]
        # One address+ACK (9), first data+ACK (9), third bit (zero-index 2).
        window = [pulses[20]["fall_ps"], pulses[21]["rise_ps"]]
        if len(rises) == 1:
            latency = rises[0] - window[0]
    failures = []
    if len(rises) != int(should_fire):
        failures.append("unexpected_event" if rises and not should_fire else "wrong_event_count")
    if falls:
        failures.append("event_did_not_remain_asserted")
    if should_fire and len(rises) == 1 and not window[0] < rises[0] < window[1]:
        failures.append("event_outside_later_target_window")
    if rows[-1]["event"] != int(should_fire):
        failures.append("wrong_final_event_level")
    return dict(id=case["id"], implementation=implementation, evidence_valid=True, legal_i2c=True,
        status="passed" if not failures else "failed", spec=spec,
        requirement_passed=not failures, requirement_failures=failures, frames=observed,
        frame_boundaries=[dict(begin_ps=f["begin_ps"], end_ps=f["end_ps"], terminated_by=f["terminated_by"]) for f in frames],
        event_rises_ps=rises, event_falls_ps=falls, expected_window_ps=window, latency_ps=latency,
        public_rows=len(rows), clocked_bits=sum(len(f["pulses"]) for f in frames))


def candidate_binding(directory):
    manifest = read(directory / "source-manifest.json")
    require(isinstance(manifest, dict) and manifest, "empty source snapshot")
    for name, digest in manifest.items():
        path = Path(name)
        require(not path.is_absolute() and ".." not in path.parts, "unsafe snapshot path")
        require(sha(directory / "source" / path) == digest, "snapshot changed: " + name)
    require(manifest[CANDIDATE_PATH] == CANDIDATE == sha(ROOT / CANDIDATE_PATH), "candidate compiler changed")
    require(manifest["experiments/transaction_lifetime/repair-plan.json"] == PLAN ==
            sha(ROOT / "experiments/transaction_lifetime/repair-plan.json"), "repair plan changed")
    require(sha(directory / "repair-plan.json") == PLAN, "run repair plan differs")
    require(manifest["experiments/transaction_lifetime/repair_run.py"] == RUNNER ==
            sha(ROOT / "experiments/transaction_lifetime/repair_run.py"), "new run adapter changed")
    record = read(directory / "candidate-binding.json")
    require(record["candidate_compiler"] == CANDIDATE_PATH and record["candidate_compiler_sha256"] == CANDIDATE and
            record["repair_plan_sha256"] == PLAN and record["original_compiler"] == "experiments/robust_trigger/program.py" and
            record["original_compiler_sha256"] == PRESERVED[record["original_compiler"]], "candidate binding metadata differs")
    for name, digest in {**qual.PRODUCTION, **PRESERVED, **OBSERVERS}.items():
        require(sha(ROOT / name) == digest, "preserved source changed: " + name)
        if name in manifest:
            require(manifest[name] == digest, "preserved snapshot changed: " + name)
    for name, digest in qual.PRODUCTION.items():
        require(manifest[name] == digest, "candidate changed hardware")
    for name in ("experiments/robust_trigger/program.py", "tools/protocol_program.py"):
        require(manifest[name] == PRESERVED[name], "candidate compiler dependency changed")
    return dict(repair_plan_sha256=PLAN, candidate_compiler_path=CANDIDATE_PATH,
        candidate_compiler_sha256=CANDIDATE, source_manifest_sha256=sha(directory / "source-manifest.json"),
        candidate_metadata_sha256=sha(directory / "candidate-binding.json"), run_adapter_sha256=RUNNER,
        source_snapshot_count=len(manifest), original_observer_sha256=OBSERVERS,
        original_source_preserved=True, manifest=manifest)


def validate_program(program):
    bare = {k: v for k, v in program.items() if k != "program_sha256"}
    require(hashlib.sha256(json.dumps(bare, sort_keys=True).encode()).hexdigest() == program["program_sha256"],
            "firmware content digest differs")
    require(program["bits_per_word"] == 16 and len(program["engines"]) == 1, "candidate architecture differs")
    words = program["engines"][0]["words"]
    require(0 < len(words) <= 64 and all(type(w) is int and 0 <= w < 65536 for w in words),
            "candidate exceeds unchanged 64-word memory")
    return len(words)


def validate_hex(directory, firmware):
    for rid, program in firmware.items():
        validate_program(program)
        words = [int(v, 16) for v in (directory / "programs" / (rid + "-0.hex")).read_text().splitlines()]
        require(words == program["engines"][0]["words"], "actual loader hex differs")


def raw_case(directory, case):
    require(Path(case["id"]).name == case["id"], "unsafe case ID")
    path = directory / "raw" / (case["id"] + ".csv")
    rows = []
    with path.open() as stream:
        for fields in csv.reader(stream):
            require(len(fields) == len(ROW_FIELDS), "raw CSV field count changed")
            rows.append(dict(zip(ROW_FIELDS, map(int, fields))))
    require(rows == case["rows"], "reported observations differ from raw simulation")
    return sha(path)


def wire_provenance(directory, stage):
    """Bind the actual local compiler invocation, offline runtime and loader files."""
    execution = read(directory / "execution.json")
    require(execution["repair_plan_sha256"] == PLAN and execution["candidate_compiler_sha256"] == CANDIDATE and
            execution["stage"] == stage, "wire execution candidate binding differs")
    code = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
            "from experiments.transaction_lifetime.program import firmware;"
            "rs=json.loads(sys.argv[2]);"
            "print(json.dumps({r['id']:{'engines':[{'words':firmware(r).words}],"
            "'bits_per_word':16} for r in rs}))")
    command = read(directory / "compiler-command.json")
    plan = read(directory / "plan.json")
    recipes = plan["recipes"] if stage == "qualification" else [plan["scope"]["recipe"]]
    require(len(command) == 7 and command[1:5] == ["-B", "-I", "-c", code] and
            command[5] == str(directory / "source") and json.loads(command[6]) == recipes,
            "compiler did not use the frozen copied candidate and recipe set")
    runtime = read(directory / "runtime.json")
    require(runtime == read(directory / "image.json") and execution["image"] == runtime["Id"], "runtime records differ")
    commands = read(directory / "commands.json")
    require(len(commands) == len(execution["commands"]) == 2, "wire execution command count differs")
    for actual, suffix in zip(commands, execution["commands"]):
        require(actual[actual.index(runtime["Id"]) + 1:] == suffix and
                actual[actual.index("--network") + 1] == "none" and "--read-only" in actual and
                actual[actual.index("--host") + 1].startswith("unix:///"), "wire runtime not local/offline/read-only")
    firmware = read(directory / "firmware.json")
    bench = (directory / "bench.v").read_text()
    require(not re.search(r"\bdut\.", bench), "wire bench accesses internal DUT state")
    loads = re.findall(r'\$readmemh\("/work/programs/([^"/]+)-0.hex",memory,0,(\d+)\);', bench)
    case_recipes = [c["spec"]["recipe"] for c in read(directory / "observations.json")["cases"]]
    require(loads == [(rid, str(len(firmware[rid]["engines"][0]["words"]) - 1)) for rid in case_recipes],
            "actual bench loader references differ from candidate image")
    return dict(compiler_command_sha256=sha(directory / "compiler-command.json"),
                candidate_words_loaded_by_public_bench=True, commands_sha256=sha(directory / "commands.json"))


def rejected_control(name, fn):
    try:
        result = fn()
    except (ValueError, KeyError, IndexError, TypeError) as error:
        return {name: dict(rejected=True, reason=str(error), execution="in-memory copy only")}
    if result.get("status") == "failed":
        return {name: dict(rejected=True, reason=result.get("requirement_failures"), execution="in-memory copy only")}
    raise ValueError("auditor accepted corrupted functional evidence: " + name)


def set_event_from(case, boundary):
    for row in case["rows"]:
        if row["t_ps"] >= boundary:
            row["event"] = 1
            row["output_value"] |= 4
            row["uio_out"] |= 64
            row["uio_in"] |= 64


def audit_qualification(directory):
    binding = candidate_binding(directory)
    binding.update(wire_provenance(directory, "qualification"))
    # Full pre-existing auditor: no qualification implementation was changed.
    report = qual.audit(directory)
    require(report["implementation"] == "ours", "wrong candidate implementation")
    firmware = read(directory / "firmware.json")
    validate_hex(directory, firmware)
    cases = read(directory / "observations.json")["cases"]
    positive = next(c for c in cases if c["spec"]["prefix"] == "none" and c["spec"]["recipe"] == "mcp"
                    and c["spec"]["target_present"])
    corrupt = copy.deepcopy(positive)
    # Keep every event alias coherent; only selected-edge timing is wrong.
    early = decode(corrupt["rows"])[-1]["pulses"][19]["fall_ps"]
    set_event_from(corrupt, early)
    recipe = next(r for r in read(directory / "plan.json")["recipes"] if r["id"] == "mcp")
    controls = rejected_control("coherent_premature_event", lambda: qual.audit_case(corrupt, "ours", recipe))
    report.update(schema="transaction-lifetime-repair-qualification-audit-v1", stage="qualification",
        directory=str(directory), candidate_binding=binding, repair_plan_sha256=PLAN,
        candidate_compiler_sha256=CANDIDATE, original_qualification_auditor_sha256=OBSERVERS["experiments/robust_trigger/audit.py"],
        program_words={rid: validate_program(p) for rid, p in firmware.items()}, corruption_controls=controls,
        original_qualification_functional_and_provenance_audit_reused=True)
    return report


def audit_lifetime(directory):
    binding = candidate_binding(directory)
    binding.update(wire_provenance(directory, "lifetime"))
    require(sha(directory / "plan.json") == lifetime.PLAN_SHA256, "original lifetime plan changed")
    observation, execution = read(directory / "observations.json"), read(directory / "execution.json")
    require(observation["implementation"] == execution["implementation"] == "ours", "wrong engine")
    require(execution["status"] == "simulation_complete" and execution["source_unchanged"] is True and
            execution["cases"] == 24 and execution["network"] == "none", "lifetime execution incomplete")
    runtime_path = directory / "runtime.json"
    if not runtime_path.exists():
        runtime_path = directory / "image.json"
    runtime = read(runtime_path)
    require(runtime["Os"] == "linux" and runtime["Architecture"] == "arm64" and
            runtime["Id"].startswith("sha256:") and execution["image"] == runtime["Id"], "runtime identity changed")
    commands = read(directory / "commands.json")
    suffixes = [["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
                 "/work/simulation.vvp", "/work/bench.v", "/work/source/src/project.v", "/work/source/src/programmable_output.v"],
                ["/opt/oss-cad-suite/bin/vvp", "/work/simulation.vvp"]]
    require(len(commands) == 2, "wrong simulation command count")
    for command, suffix in zip(commands, suffixes):
        require(command[command.index(runtime["Id"]) + 1:] == suffix, "unreviewed compiled input")
        require(command[command.index("--network") + 1] == "none" and "--read-only" in command and
                command[command.index("--host") + 1].startswith("unix:///"), "runtime not local offline read-only")
    require("MATRIX_COMPLETE" in (directory / "simulation.log").read_text(), "lifetime completion absent")
    firmware = read(directory / "firmware.json")
    require(set(firmware) == {"mcp"}, "wrong lifetime firmware set")
    validate_hex(directory, firmware)
    cases = observation["cases"]
    expected = set(itertools.product(TRACES, ("stop",), (5000000, 1300000), (0, 25000)))
    expected |= set(itertools.product(("short_then_unrelated", "short_then_target"), ("restart",),
                                     (5000000, 1300000), (0, 25000)))
    actual = [tuple(c["spec"][k] for k in ("trace", "termination", "half_period_ps", "phase_ps")) for c in cases]
    require(len(cases) == len(set(actual)) == 24 and set(actual) == expected, "lifetime matrix changed")
    require(len({c["id"] for c in cases}) == 24, "duplicate lifetime IDs")
    results, hashes = [], {}
    for case in cases:
        try:
            hashes[case["id"]] = raw_case(directory, case)
            require(case["program_sha256"] == firmware["mcp"]["program_sha256"], "case firmware changed")
            results.append(audit_lifetime_case(case))
        except (ValueError, KeyError, IndexError, TypeError) as error:
            results.append(dict(id=case["id"], status="failed", evidence_valid=False, error=str(error)))
    negative = copy.deepcopy(next(c for c in cases if c["spec"]["trace"] == "short_then_unrelated"))
    boundary = decode(negative["rows"])[2]["pulses"][2]["fall_ps"]
    set_event_from(negative, boundary)
    controls = rejected_control("stale_counter_event_after_short_read", lambda: audit_lifetime_case(negative))
    passed = sum(r["status"] == "passed" for r in results)
    latencies = [r["latency_ps"] for r in results if r.get("latency_ps") is not None]
    return dict(schema="transaction-lifetime-repair-lifetime-audit-v1", stage="lifetime", directory=str(directory),
        status="passed" if passed == 24 else "failed", implementation="ours", passed_cases=passed, failed_cases=24-passed,
        plan_sha256=lifetime.PLAN_SHA256, repair_plan_sha256=PLAN, candidate_binding=binding,
        candidate_compiler_sha256=CANDIDATE, program_words={rid: validate_program(p) for rid, p in firmware.items()},
        firmware_sha256=sha(directory / "firmware.json"), observations_sha256=sha(directory / "observations.json"),
        source_manifest_sha256=sha(directory / "source-manifest.json"), bench_sha256=sha(directory / "bench.v"),
        legal_cases=sum(r.get("legal_i2c", False) for r in results), public_rows=sum(r.get("public_rows", 0) for r in results),
        latency_ps_range=[min(latencies), max(latencies)] if latencies else None, raw_csv_sha256=hashes,
        artifact_sha256={p: sha(directory / p) for p in ("execution.json", "simulation.log", "compile.log", "commands.json", "stimuli.json")},
        cases=results, corruption_controls=controls)


def audit_native(directory):
    binding = candidate_binding(directory)
    require(sha(directory / "plan.json") == qual.PLAN_SHA256, "original robust plan changed")
    plan, manifest = read(directory / "plan.json"), binding["manifest"]
    for name, digest in native.ORIGINAL.items():
        require(manifest["experiments/mcp23017_autonomous/" + name] == digest, "native component changed")
    execution, finish = read(directory / "execution.json"), read(directory / "finish.json")
    require(execution["status"] == "simulation_complete" and execution["suite_passed"] is True and
            execution["returncode"] == finish["returncode"] == 0 and finish["sources_unchanged"] is True,
            "native execution failed or source changed")
    require(execution["implementation"] == "ours" and execution["cases"] == 84, "native identity/count changed")
    sources = ["src/programmable_output.v", "src/project.v"]
    require(execution["compiled_sources"] == sources, "native hardware inputs changed")
    wrapper = ("`timescale 1ps/1ps\nmodule tb;\nreg clk,rst_n,ena;reg[7:0]ui_in,uio_in;"
               "wire[7:0]uo_out,uio_out,uio_oe;\ntt_um_stephen_ebert_protocol dut(.*);\nendmodule\n")
    require((directory / "tb.v").read_text() == wrapper, "native wrapper changed")
    makefile = (directory / "Makefile").read_text().splitlines()
    require("VERILOG_SOURCES=" + " ".join("/work/" + s for s in sources) + " /out/tb.v" in makefile,
            "native Makefile inputs changed")
    bench = (directory / "source/experiments/robust_trigger/native_bench.py").read_text()
    require(set(re.findall(r"\bdut\.([a-zA-Z_][a-zA-Z_0-9]*)", bench)) <=
            {"clk", "rst_n", "ena", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe"}, "native internal access")
    image, command = read(directory / "image.json"), read(directory / "command.json")
    require(image["Os"] == "linux" and image["Architecture"] == "arm64" and image["Id"].startswith("sha256:") and
            image["Id"] in command, "native runtime identity changed")
    require(command[command.index("--network") + 1] == "none" and "--read-only" in command and
            command[command.index("--host") + 1].startswith("unix:///"), "native runtime not local offline read-only")
    gate, receipt = read(directory / "gate-plan.json"), read(directory / "qualification-audit.json")
    qualified = read(directory / "qualification-firmware.json")
    require(gate["status"] == "declared_before_execution" and gate["plan_sha256"] == qual.PLAN_SHA256 and
            gate["implementation"] == "ours" and gate["cases"] == 84 and gate["clock_hz"] == 20000000 and
            gate["controller_step_ps"] == 50000, "native preexecution gate changed")
    require(gate["repair_plan_sha256"] == PLAN and gate["candidate_compiler_sha256"] == CANDIDATE,
            "native candidate metadata changed")
    require(gate["qualification_audit_sha256"] == sha(directory / "qualification-audit.json") and
            gate["qualification_firmware_sha256"] == sha(directory / "qualification-firmware.json") == receipt["firmware_sha256"],
            "qualification receipt/content binding changed")
    require(receipt["status"] == "passed" and receipt["passed_cases"] == 112 and receipt["failed_cases"] == 0 and
            receipt["implementation"] == "ours" and receipt["plan_sha256"] == qual.PLAN_SHA256 and
            receipt["repair_plan_sha256"] == PLAN and receipt["candidate_compiler_sha256"] == CANDIDATE,
            "new candidate was not qualified")
    require(sha(receipt["auditor_source_path"]) == receipt["auditor_sha256"], "qualification auditor snapshot changed")
    qualification_dir = Path(receipt["directory"])
    for field, name in (("observations_sha256", "observations.json"), ("firmware_sha256", "firmware.json"),
                        ("source_manifest_sha256", "source-manifest.json"), ("bench_sha256", "bench.v")):
        require(receipt[field] == sha(qualification_dir / name), "qualified artifact changed: " + name)
    matrix, cases = read(directory / "matrix.json"), read(directory / "observations.json")
    require(matrix["implementation"] == "ours" and matrix["recipe"] == next(r for r in plan["recipes"] if r["id"] == "mcp"),
            "native recipe changed")
    require(matrix["program"] == qualified["mcp"] and matrix["program"]["program_sha256"] == gate["program_sha256"],
            "native did not execute qualified firmware")
    validate_program(matrix["program"])
    expected = set(itertools.product(plan["prefixes"], old.VARIANTS, (100, 26), (0, 25)))
    actual = [tuple(c["spec"][k] for k in ("prefix", "variant", "half_period_clocks", "phase_ns")) for c in cases]
    require(len(cases) == len(set(actual)) == 84 and set(actual) == expected, "native matrix changed")
    require([c["spec"] for c in cases] == matrix["cases"], "native observations differ from frozen matrix")
    require(all(c["spec"]["condition"] == "during_intfb" and c["spec"]["implementation"] == "ours" for c in cases),
            "native scope changed")
    native.native_sources(directory, manifest, old)
    results = []
    for case in cases:
        try:
            results.append(native.audit_case(case, "ours", matrix["recipe"], qual, old))
        except (ValueError, KeyError, IndexError, TypeError) as error:
            results.append(dict(id=case["spec"]["id"], status="failed", error=str(error)))
    corrupt = copy.deepcopy(next(c for c in cases if c["spec"]["variant"] == "old"))
    corrupt["native_final"]["delivered"] = 1
    next(r["payload"] for r in corrupt["native_ipc"] if r["direction"] == "request" and
         r["payload"]["kind"] == "summary")["delivered"] = 1
    controls = rejected_control("coherent_wrong_native_delivery", lambda: native.audit_case(corrupt, "ours", matrix["recipe"], qual, old))
    good = [r for r in results if r["status"] == "passed"]
    artifacts = ("plan.json", "matrix.json", "gate-plan.json", "qualification-audit.json", "qualification-firmware.json",
                 "source-manifest.json", "observations.json", "execution.json", "finish.json", "command.json", "image.json",
                 "tb.v", "Makefile", "simulation.log", "results.xml", "native/manifest.json")
    return dict(schema="transaction-lifetime-repair-native-audit-v1", stage="native", directory=str(directory),
        status="passed" if len(good) == 84 else "failed", implementation="ours", passed_cases=len(good), failed_cases=84-len(good),
        plan_sha256=qual.PLAN_SHA256, repair_plan_sha256=PLAN, candidate_binding=binding,
        candidate_compiler_sha256=CANDIDATE, program_words=validate_program(matrix["program"]),
        qualification_receipt_sha256=sha(directory / "qualification-audit.json"), cases=results, corruption_controls=controls,
        decoded_register_reads=sum(r["decoded_reads"] for r in good), whole_case_public_rows=sum(r["whole_case_pin_rows"] for r in good),
        native_public_rows=sum(r["pin_rows"] for r in good), latency_ps_range=[min(r["trigger_to_event_ps"] for r in good),
            max(r["trigger_to_event_ps"] for r in good)] if good else None,
        native_phase_residues_ps={str(p): sorted({x for r in good if r["phase_ns"] * 1000 == p
            for x in r["native_edge_phase_residues_ps"]}) for p in (0, 25000)},
        artifact_sha256={name: sha(directory / name) for name in artifacts},
        adaptation="Original native functional core and source checks; new candidate qualification receipt is bound explicitly instead of changing the original auditor whitelist.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("qualification", "lifetime", "native"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output, directory = args.output.resolve(), args.directory.resolve()
    require(ROOT / "build" in output.parents and output.parent.name.startswith("transaction-lifetime-repair-audit-"),
            "use an independent build/transaction-lifetime-repair-audit-* output directory")
    require(not output.exists(), "refusing to replace existing audit evidence")
    output.parent.mkdir(parents=True, exist_ok=True)
    own_sha = sha(__file__)
    snapshot = output.parent / ("auditor-" + own_sha + ".py")
    if not snapshot.exists():
        snapshot.write_bytes(Path(__file__).read_bytes())
    require(sha(snapshot) == own_sha, "auditor snapshot changed")
    try:
        report = {"qualification": audit_qualification, "lifetime": audit_lifetime, "native": audit_native}[args.stage](directory)
    except (ValueError, KeyError, IndexError, TypeError, OSError) as error:
        report = dict(schema="transaction-lifetime-repair-rejected-audit-v1", status="failed", stage=args.stage,
                      directory=str(directory), error=type(error).__name__ + ": " + str(error), repair_plan_sha256=PLAN)
    report.update(auditor_sha256=own_sha, auditor_source_path=str(snapshot),
        limitations=["Source-guided bug discovery and directed regression; no new algorithm or automatic discovery claim.",
                     "Bounded digital RTL, immutable original loader and hardware; no new physical or full Linux-kernel claim.",
                     "Original ours 2/4 and Tempo 4/4 lifetime evidence remains separate and unchanged; no overall competitor superiority inferred."])
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "stage", "passed_cases", "failed_cases", "error") if k in report}))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
