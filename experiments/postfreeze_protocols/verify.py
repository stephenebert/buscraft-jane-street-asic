#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify the post-freeze protocol evidence offline using Python's stdlib only.

This checks saved observations; it does not rebuild or simulate the chip and
never imports firmware, assembler, runner, or DUT-model code.  The independent
decoder is loaded from each execution's hash-bound source snapshot.
"""

import argparse
import csv
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
import zipfile


TOP = "buscraft-postfreeze-protocols"
PLAN_COMMIT = "cfba5131ab1ed2e256ec34855a9d95e526f2e9e0"
PLAN_SHA256 = "05fca391dc0a692f1015407a2979d57b4320a07e1da91261dc90534a5343bd93"
HARDWARE_COMMIT = "7618e9259abf21a20e74d1504e342b2a3f5e75df"
AMENDMENT_COMMIT = "7fea3533241efc4978b62ee3bb540e08f1dd6f65"
AMENDMENT_PATH = "docs/postfreeze-simulator-amendment.md"
AMENDMENT_SHA256 = "1e56b08ac64d8eac74264b320a0407df33da035a31a40e325475ccbc22067ae4"
ADAPTER_PATH = "experiments/postfreeze_protocols/simulation_adapter.sv"
PLAN_PATH = "docs/postfreeze-protocol-plan.md"
FIXED_SOURCES = {
    PLAN_PATH: PLAN_SHA256,
    AMENDMENT_PATH: AMENDMENT_SHA256,
    "src/flex_top.v": "5b23fa519bdc061b959e2396bd9f692ce8db9b7269a8c497ba1487e496d4192f",
    "src/flex_core.v": "96dc23c7b820e167226baeadf480ddf430d054e8e45cb51a4752117d6703d9e9",
    "src/flex_loader.v": "cfaf5d3c233aa6ce1c08df80a16f878a179bcf9beb7f03c22c054bb272262b2b",
    "gates/sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
    "gates/sg13cmos5l_stdcell.v": "485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735",
    "gates/tt_um_stephen_ebert_flex.nl.v": "c317725c4ce3e4a1f6edc17c7be701c05ed2a07f5564078b03c6fd2144cc5680",
}
COMMON_CLOSURE = {
    *FIXED_SOURCES,
    "tools/protocol_program.py", "tools/hardware_profile.py",
    "experiments/hx711_timing/loader_tasks.vh",
    "experiments/postfreeze_protocols/bench.v",
    "experiments/postfreeze_protocols/run.py",
    "experiments/postfreeze_protocols/decode.py",
}
PS2_BYTES = (0x00, 0xff, 0x55, 0xaa, 0x1c, 0xf0, 0x1c, 0xe0, 0x14, 0xe0, 0xf0, 0x14)
WIEGAND_VALUES = {(0, 0), (0, 1), (128, 0), (170, 31527), (255, 65535), (170, 21845)}
TRACE_COLUMNS = ("time_ps", "external", "out", "oe", "pins", "active", "done")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text())


def safe_path(root, name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
        raise ValueError("Unsafe relative path: " + name)
    target = root.joinpath(*relative.parts)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("Path escapes packet: " + name)
    return target


def normalized_decode(value):
    value = dict(value)
    value.pop("capture", None)
    return value


def trace_rows(path):
    with Path(path).open(newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != TRACE_COLUMNS:
            raise ValueError("Unexpected raw trace column order")
        return [tuple(int(row[key], 10) for key in TRACE_COLUMNS) for row in reader]


def external_clock_low_durations(rows):
    active = [row for row in rows if row[5] == 1]
    if not active:
        return []
    start = active[0][0] if not active[0][1] & 1 else None
    durations = []
    for previous, row in zip(active, active[1:]):
        if previous[1] & 1 and not row[1] & 1:
            start = row[0]
        elif not previous[1] & 1 and row[1] & 1 and start is not None:
            durations.append(row[0] - start)
            start = None
    return durations


def ps2_expected():
    expected = {f"good-{index:02d}-{value:02x}": {"byte": value, "kind": "good", "params": {}}
                for index, value in enumerate(PS2_BYTES)}
    expected.update({
        "parity-error": {"byte": 0x55, "kind": "bad", "defect": "parity", "params": {"parity_error": True}},
        "bad-stop": {"byte": 0x55, "kind": "bad", "defect": "stop", "params": {"bad_stop": True}},
        "fast-clock": {"byte": 0x55, "kind": "bad", "defect": "timing", "params": {"half_period": 800}},
        "preframe-inhibit": {"byte": 0x55, "kind": "good", "params": {}, "preinhibit_us": 200},
        "midframe-inhibit": {"byte": 0x55, "kind": "limitation", "params": {}, "midinhibit_us": 2000},
    })
    return expected


def wiegand_defect(value):
    return {
        "leading-parity": "leading_parity", "leading_parity": "leading_parity",
        "leading-parity-error": "leading_parity", "leading_parity_error": "leading_parity",
        "trailing-parity": "trailing_parity", "trailing_parity": "trailing_parity",
        "trailing-parity-error": "trailing_parity", "trailing_parity_error": "trailing_parity",
        "truncated": "truncated", "truncated-frame": "truncated", "truncate": "truncated", "pulse_count": "truncated",
        "overlap": "simultaneous_low", "simultaneous": "simultaneous_low",
        "simultaneous-low": "simultaneous_low", "simultaneous_low": "simultaneous_low",
        "short-pulse": "short_pulse", "short_pulse": "short_pulse", "pulse-width": "short_pulse",
        "timing": "short_pulse", "pulse_width_timing": "short_pulse",
    }.get(value)


class Auditor:
    def __init__(self, root, attempts_root=None):
        self.root = Path(root).resolve()
        self.attempts_root = Path(attempts_root).resolve() if attempts_root is not None else self.root / "attempts"
        self.errors = []
        self.checks = 0
        self.primary = {}
        self.attempts = []
        self.compatibility_result = {}
        self.crosscheck_result = {}
        self.toolchain_result = None
        self.verifier_preparation = []

    def check(self, condition, code, message, path=None):
        self.checks += 1
        if not condition:
            error = dict(code=code, message=message)
            if path is not None:
                try:
                    error["path"] = str(Path(path).relative_to(self.root))
                except ValueError:
                    error["path"] = str(path)
            self.errors.append(error)
        return bool(condition)

    def manifest(self):
        manifest = read_json(self.root / "SHA256manifest.json")
        self.check(manifest.get("algorithm") == "sha256", "manifest_algorithm", "Manifest algorithm is not sha256")
        expected = manifest["files"]
        actual = {str(path.relative_to(self.root).as_posix()) for path in self.root.rglob("*")
                  if path.is_file() and path != self.root / "SHA256manifest.json"}
        self.check(set(expected) == actual, "manifest_file_set", "Manifest does not cover every packet file exactly")
        for name, digest in sorted(expected.items()):
            path = safe_path(self.root, name)
            self.check(path.is_file() and not path.is_symlink() and sha(path) == digest,
                       "manifest_hash", "File bytes do not match manifest", path)

    def source_hashes(self, directory, primary=False, declared=None):
        path = directory / "source-hashes.json"
        if not path.exists():
            if declared is None:
                self.check(not primary, "source_hashes_missing", "Primary execution has no source closure hashes", path)
                return {}
            bound = declared
        else:
            bound = read_json(path)
        snapshot_files = {p.relative_to(directory / "sources").as_posix()
                          for p in (directory / "sources").rglob("*") if p.is_file()}
        self.check(set(bound) == snapshot_files, "source_closure", "Source snapshot and bound file set differ", directory)
        for name, expected in sorted(bound.items()):
            source = safe_path(directory / "sources", name)
            self.check(source.is_file() and sha(source) == expected,
                       "source_hash", "Execution source differs from bound bytes", source)
            if name in FIXED_SOURCES:
                self.check(expected == FIXED_SOURCES[name], "frozen_source", "Frozen source identity differs", source)
        if primary:
            self.check(COMMON_CLOSURE <= set(bound), "source_closure", "Required execution source dependency is absent", directory)
        return bound

    def declaration(self, protocol, report, directory):
        cases = report.get("cases", [])
        names = [case.get("name") for case in cases]
        self.check(all(isinstance(name, str) and name and "/" not in name and ".." not in name for name in names),
                   "case_names", "Invalid case name", directory)
        self.check(len(set(names)) == len(names), "case_names", "Repeated case name", directory)
        if protocol == "ps2":
            expected = ps2_expected()
            self.check(set(names) == set(expected), "declared_cases", "PS/2 selection is not the full predeclared case family", directory)
            for case in cases:
                wanted = expected.get(case.get("name"))
                if wanted:
                    self.check(all(case.get(key) == value for key, value in wanted.items()),
                               "declared_case", "PS/2 case parameters differ from predeclaration", directory)
        else:
            good = [case for case in cases if case.get("kind") == "good"]
            bad = [case for case in cases if case.get("kind") == "bad"]
            self.check(len(cases) == 11 and len(good) == 6 and len(bad) == 5,
                       "declared_cases", "Wiegand requires six good vectors and five controls", directory)
            values = {(case.get("facility"), case.get("credential_id")) for case in good}
            self.check(values == WIEGAND_VALUES, "declared_cases", "Wiegand vectors differ from predeclaration", directory)
            defects = [wiegand_defect(case.get("defect")) for case in bad]
            self.check(set(defects) == {"leading_parity", "trailing_parity", "truncated", "simultaneous_low", "short_pulse"},
                       "declared_controls", "Wiegand control family differs from predeclaration", directory)
        return {case["name"]: case for case in cases}

    def compatibility(self, metadata):
        directory = safe_path(self.root, metadata["cell_compatibility"])
        report = read_json(directory / "result.json")
        bound = self.source_hashes(directory, declared=report.get("source_hashes"))
        self.check(report.get("schema") == "postfreeze-cell-compatibility-v1" and report.get("status") == "passed" and
                   report.get("amendment_commit") == AMENDMENT_COMMIT and report.get("amendment_sha256") == AMENDMENT_SHA256,
                   "cell_compatibility", "Cell compatibility receipt or amendment identity differs", directory)
        self.check(report.get("source_hashes") == bound and ADAPTER_PATH in bound,
                   "cell_sources", "Cell compatibility source closure or adapter is missing", directory)
        for model in ("sg13cmos5l_udp.v", "sg13cmos5l_stdcell.v"):
            entries = [digest for name, digest in bound.items() if Path(name).name == model]
            self.check(entries == [FIXED_SOURCES["gates/" + model]],
                       "cell_sources", "Cell compatibility did not use original hash-checked IHP model", directory)
        required = {"icarus-original", "icarus-alias", "verilator-original", "verilator-alias"}
        cases = report.get("cases", {})
        self.check(set(cases) == required, "cell_cases", "Cell compatibility matrix is incomplete", directory)
        traces, mismatch_counts = {}, {}
        for name in sorted(required & set(cases)):
            case = cases[name]
            trace = safe_path(directory, case["trace"])
            self.check(sha(trace) == case.get("trace_sha256"), "cell_trace_hash", "Cell trace hash differs", trace)
            with trace.open(newline="") as stream:
                reader = csv.DictReader(stream)
                columns = tuple(reader.fieldnames or ())
                base_columns = ("time_ps", "clk", "reset_b", "d", "q", "expected")
                self.check(columns in (base_columns, base_columns + ("alias_reset_b",)),
                           "cell_trace_schema", "Unexpected cell trace columns", trace)
                rows = [tuple(int(row[key], 10) for key in columns)
                        for row in reader]
            self.check(bool(rows) and rows[0][2] == 0, "cell_reset", "Cell stimulus must begin with reset asserted", trace)
            declared_rows = case.get("observed_rows")
            if isinstance(declared_rows, list):
                actual_rows = [dict(zip(columns, row)) for row in rows]
                self.check(actual_rows == declared_rows, "cell_rows", "Cell observations differ from saved receipt", trace)
            else:
                self.check(len(rows) == declared_rows, "cell_rows", "Cell observation count differs", trace)
            expected_q, previous_clock, previous_time = 0, 0, -1
            q_mismatches = 0
            for row in rows:
                time_ps, clock, reset_b, data, q, stored_expected = row[:6]
                self.check(time_ps >= previous_time and all(value in (0, 1) for value in (clock, reset_b, data, q, stored_expected)),
                           "cell_trace_values", "Invalid cell stimulus/observation", trace)
                if len(row) == 7:
                    self.check(row[6] == reset_b, "cell_alias_stimulus", "Mirrored reset stimulus differs from physical reset pin", trace)
                if reset_b == 0:
                    expected_q = 0
                elif previous_clock == 0 and clock == 1:
                    expected_q = data
                self.check(stored_expected == expected_q, "cell_expected", "Stored cell expectation differs from independently derived flop behavior", trace)
                q_mismatches += q != expected_q
                previous_clock, previous_time = clock, time_ps
            expected_pass = name != "verilator-original"
            self.check(case.get("expected_pass") is expected_pass, "cell_control", "Unexpected cell control expectation", trace)
            if expected_pass:
                self.check(case.get("returncode") == 0 and q_mismatches == 0,
                           "cell_function", "Compatible cell did not match independent reset/D/clock behavior", trace)
            else:
                self.check(case.get("returncode") != 0 and q_mismatches > 0,
                           "cell_negative_control", "Original Verilator negative control did not expose reset-model incompatibility", trace)
            traces[name], mismatch_counts[name] = rows, q_mismatches
        if {"icarus-original", "icarus-alias", "verilator-alias"} <= set(traces):
            self.check(traces["icarus-original"] == traces["icarus-alias"] == traces["verilator-alias"],
                       "cell_trace_comparison", "Original Icarus and both alias-equipped cell traces differ", directory)
        self.compatibility_result = dict(source_directory=metadata["cell_compatibility"],
                                         adapter_sha256=bound.get(ADAPTER_PATH),
                                         receipt_sha256=sha(directory / "result.json"),
                                         observed_rows={name: len(rows) for name, rows in traces.items()},
                                         independently_derived_q_mismatches=mismatch_counts)

    def icarus_crosscheck(self, metadata):
        name = metadata["icarus_crosscheck_attempt"]
        directory = safe_path(self.attempts_root, name)
        report = read_json(directory / "result.json")
        self.source_hashes(directory)
        self.check(report.get("status") == "passed" and report.get("protocol") == "ps2" and
                   report.get("simulator") == "icarus" and report.get("hardware_commit") == HARDWARE_COMMIT and
                   report.get("plan_commit") == PLAN_COMMIT and report.get("plan_sha256") == PLAN_SHA256,
                   "icarus_crosscheck", "Original Icarus full-frame crosscheck did not pass", directory)
        primary_dir = safe_path(self.attempts_root, metadata["primary_attempts"]["ps2"])
        decoder_path = directory / "sources/experiments/postfreeze_protocols/decode.py"
        spec = importlib.util.spec_from_file_location("buscraft_icarus_crosscheck_decoder", decoder_path)
        decoder = importlib.util.module_from_spec(spec)
        previous = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec.loader.exec_module(decoder)
        finally:
            sys.dont_write_bytecode = previous
        comparisons = []
        for record in report.get("results", []):
            if record.get("model") != "gates" or record.get("kind") != "good":
                continue
            case_name, engine = record["case"], record["engine"]
            case_dir = directory / "cases" / f"{case_name}-engine{engine}-gates"
            raw = case_dir / "pins.csv"
            decoded = decoder.decode_ps2(raw)
            self.check(record.get("status") == "passed" and record.get("returncode") == 0 and
                       record.get("public_final_status", {}).get("fault") == 0 and decoded.get("valid") is True and
                       sha(raw) == record.get("trace_sha256") and
                       normalized_decode(decoded) == normalized_decode(record.get("decoded", {})),
                       "icarus_crosscheck_case", "Original Icarus full-frame observation did not verify", raw)
            a = trace_rows(raw)
            b = trace_rows(primary_dir / "cases" / f"{case_name}-engine{engine}-gates/pins.csv")
            equal = a == b
            self.check(equal, "icarus_crosscheck_trace", "Original Icarus and adapted Verilator full-frame traces differ", raw)
            comparisons.append(dict(case=case_name, engine=engine, exact_rows_equal=equal, rows=[len(a), len(b)]))
        self.check(bool(comparisons), "icarus_crosscheck_case", "No original Icarus gate frame was retained", directory)
        self.crosscheck_result = dict(attempt=name, comparisons=comparisons)

    def compile_receipt(self, directory, model, report, bound, visited=None):
        visited = set() if visited is None else visited
        identity = (directory.name, model)
        if identity in visited:
            raise ValueError("Reused compilation receipt cycle")
        visited.add(identity)
        path = directory / (model + "-compile.json")
        receipt = read_json(path)
        self.check(receipt.get("returncode") == 0 and
                   bool(re.fullmatch(r"[0-9a-f]{64}", receipt.get("binary_sha256", ""))),
                   "compile_receipt", "Compilation receipt is unsuccessful or has no executable hash", path)
        if "reused_from" not in receipt:
            return receipt
        origin_name = Path(receipt["reused_from"]).name
        origin = safe_path(self.attempts_root, origin_name)
        origin_path = origin / (model + "-compile.json")
        origin_receipt = read_json(origin_path)
        self.check(sha(origin_path) == receipt.get("origin_compile_receipt_sha256") and
                   origin_receipt == receipt.get("origin_receipt") and
                   receipt.get("binary_sha256") == origin_receipt.get("binary_sha256"),
                   "reused_compile", "Reused executable is not bound to its original compilation receipt", path)
        closure = {"src/flex_top.v", "src/flex_core.v", "src/flex_loader.v",
                   "experiments/hx711_timing/loader_tasks.vh", "experiments/postfreeze_protocols/bench.v"}
        if model == "gates":
            closure = {name for name in FIXED_SOURCES if name.startswith("gates/")} | {
                "experiments/hx711_timing/loader_tasks.vh", "experiments/postfreeze_protocols/bench.v"}
            if report.get("simulator") == "verilator":
                closure.add(ADAPTER_PATH)
        expected_closure = {name: bound.get(name) for name in closure}
        origin_bound = read_json(origin / "source-hashes.json")
        self.check(receipt.get("verified_input_closure") == expected_closure and
                   all(origin_bound.get(name) == digest for name, digest in expected_closure.items()),
                   "reused_compile_inputs", "Complete reused compilation-input closure differs", path)
        origin_report = read_json(origin / "result.json")
        tool = "verilator" if report.get("simulator") == "verilator" else "iverilog"
        self.check(origin_report.get("simulator") == report.get("simulator") and
                   origin_report.get("tools", {}).get(tool, {}).get("sha256") == report.get("tools", {}).get(tool, {}).get("sha256"),
                   "reused_compile_tool", "Reused build has another simulator/compiler identity", path)
        return self.compile_receipt(origin, model, origin_report, origin_bound, visited)

    def toolchain_after_build(self, metadata):
        name = metadata.get("toolchain_post_build")
        if name is None:
            self.check(not (self.root / "supplements/toolchain-post-build.json").exists(),
                       "toolchain_inventory", "After-build receipt exists but is not declared")
            return
        path = safe_path(self.root, name)
        report = read_json(path)
        self.check(report.get("schema") == "buscraft-postfreeze-toolchain-after-build-v1" and
                   report.get("observation_stage") == "after-build" and report.get("not_prebuild_attestation") is True and
                   bool(report.get("observed_at_utc")),
                   "toolchain_observation_scope", "Tool receipt must explicitly describe an after-build observation", path)
        tools = report.get("tools", {})
        required = {"verilator_wrapper", "verilator_binary_wrapper", "verilator_bin", "cxx_driver", "cxx_compiler"}
        self.check(required <= set(tools), "toolchain_tools", "After-build tool inventory is incomplete", path)
        for tool in tools.values():
            self.check(bool(re.fullmatch(r"[0-9a-f]{64}", tool.get("sha256", ""))) and
                       isinstance(tool.get("bytes"), int) and tool["bytes"] > 0 and
                       bool(tool.get("path")) and bool(tool.get("resolved_path")) and
                       bool(tool.get("version")) and tool.get("version_returncode") == 0,
                       "toolchain_identity", "Captured tool identity/version fields are incomplete", path)
        resolution = report.get("cxx_driver_resolution", {})
        self.check(resolution.get("observation_stage") == "after-build" and resolution.get("executed_compilation") is False and
                   "-###" in resolution.get("command", []) and resolution.get("returncode") == 0 and
                   resolution.get("resolved_frontend_path") == tools.get("cxx_compiler", {}).get("path"),
                   "toolchain_resolution_scope", "C++ frontend mapping is not labeled as a current dry-run observation", path)
        selected = {(name, model) for name in metadata["primary_attempts"].values() for model in ("rtl", "gates")}
        observations = report.get("native_binaries", [])
        self.check({(row.get("attempt"), row.get("model")) for row in observations} == selected and len(observations) == len(selected),
                   "toolchain_native_inventory", "After-build native-binary inventory differs from primary compile matrix", path)
        native_hashes = {}
        for observation in observations:
            receipt_path = safe_path(self.attempts_root, observation["compile_receipt_path"])
            receipt = read_json(receipt_path)
            self.check(sha(receipt_path) == observation.get("compile_receipt_sha256") and receipt.get("returncode") == 0 and
                       observation.get("compile_returncode") == 0 and observation.get("hash_matches_compile_receipt") is True and
                       observation.get("binary_sha256") == observation.get("recorded_binary_sha256") == receipt.get("binary_sha256"),
                       "toolchain_native_receipt", "After-build binary observation differs from retained compilation receipt", receipt_path)
            native_hashes[(observation["attempt"], observation["model"])] = observation.get("binary_sha256")
        for model in ("rtl", "gates"):
            hashes = {digest for (attempt, observed_model), digest in native_hashes.items() if observed_model == model}
            self.check(len(hashes) == 1, "toolchain_reuse", "Primary protocols did not retain identical compiled model binaries", path)
        self.check(report.get("compile_receipt_consistency") is True and
                   all(row.get("same_binary_sha256") is True for row in report.get("reuse_consistency", [])),
                   "toolchain_native_receipt", "After-build consistency summary is not true", path)
        for evidence in report.get("compile_log_evidence", []):
            log = safe_path(self.attempts_root, evidence["path"])
            self.check(sha(log) == evidence.get("sha256"), "toolchain_compile_log", "Compile log bytes differ from tool observation", log)
            lines = log.read_text().splitlines()
            for reference in evidence.get("first_cxx_commands", []):
                number = reference.get("line", 0)
                self.check(1 <= number <= len(lines) and reference.get("driver_token", "") in lines[number - 1] and
                           reference.get("optimization", "") in lines[number - 1],
                           "toolchain_compile_reference", "Recorded C++ command/optimization line does not match compile log", log)
        for attempt in metadata["primary_attempts"].values():
            execution = read_json(safe_path(self.attempts_root, attempt) / "result.json")
            self.check(execution.get("tools", {}).get("verilator", {}).get("sha256") == tools.get("verilator_wrapper", {}).get("sha256"),
                       "toolchain_wrapper", "After-build wrapper observation differs from primary tool receipt", path)
        self.toolchain_result = dict(observation_stage="after-build", observed_at_utc=report.get("observed_at_utc"),
                                     tool_sha256={name: value.get("sha256") for name, value in tools.items()},
                                     native_compile_receipts_checked=len(observations),
                                     limitation="Captured current tool hashes are not pre-build attestation; tool and simulator executable bytes are excluded")

    def verifier_history(self, metadata):
        for name in metadata.get("verifier_preparation_history", []):
            directory = safe_path(self.root, name)
            report = read_json(directory / "result.json")
            bound = self.source_hashes(directory, declared=report.get("source_hashes"))
            self.check(report.get("schema") == "buscraft-postfreeze-verifier-preparation-v1" and
                       report.get("status") == "corrected-validator-classification" and
                       report.get("dut_failure") is False and report.get("case_excluded") is False,
                       "verifier_preparation", "Validator preparation must remain separate from DUT conformance", directory)
            for evidence, digest in report.get("evidence_hashes", {}).items():
                path = safe_path(directory, evidence)
                self.check(sha(path) == digest, "verifier_history_hash", "Validator preparation observation bytes differ", path)
            original = read_json(safe_path(directory, report["original_observation"]))
            prior = read_json(safe_path(directory, report["prior_replay"]))
            corrected = read_json(safe_path(directory, report["corrected_replay"]))
            reconstruction = report.get("source_reconstruction", {})
            self.check(original.get("old_verifier_hash_captured_at_that_time") is False and
                       reconstruction.get("old_hash_captured_at_initial_failure") is False,
                       "verifier_history_scope", "Reconstructed prior validator must not be labeled a contemporaneous hash capture", directory)
            self.check(original.get("checks") == prior.get("checks") == 1954 and
                       original.get("status") == prior.get("status") == "failed" and
                       original.get("errors") == prior.get("errors") and len(prior.get("errors", [])) == 4 and
                       {row.get("code") for row in prior.get("errors", [])} == {"bad_case_extra_errors"},
                       "verifier_prior_observation", "Retained initial validator failure differs from its reconstructed replay", directory)
            self.check(corrected.get("status") == "passed" and corrected.get("checks") == 2058 and corrected.get("errors") == [],
                       "verifier_corrected_observation", "Corrected validator replay did not pass", directory)
            source_names = ("experiments/postfreeze_protocols/verify-before-overlap-classification.py",
                            "experiments/postfreeze_protocols/verify-after-overlap-classification.py")
            self.check(reconstruction.get("prior_reconstructed_verifier_sha256") == bound.get(source_names[0]) and
                       reconstruction.get("basis_corrected_verifier_sha256") == bound.get(source_names[1]),
                       "verifier_reconstruction_hash", "Reconstructed/corrected validator source hash differs", directory)
            fresh = []
            for index, source in enumerate(source_names):
                path = safe_path(directory / "sources", source)
                spec = importlib.util.spec_from_file_location("buscraft_retained_validator_" + str(index), path)
                module = importlib.util.module_from_spec(spec)
                previous = sys.dont_write_bytecode
                sys.dont_write_bytecode = True
                try:
                    spec.loader.exec_module(module)
                finally:
                    sys.dont_write_bytecode = previous
                audit = module.Auditor(self.root, self.attempts_root)
                audit.compatibility(metadata)
                for protocol, attempt in metadata["primary_attempts"].items():
                    audit.primary_attempt(protocol, attempt)
                audit.icarus_crosscheck(metadata)
                audit.toolchain_after_build(metadata)
                expected = prior if index == 0 else corrected
                # Old receipts contain live workspace paths; packet replay
                # contains relative packet paths.  Preserve the case suffix.
                canonical = lambda errors: sorted((row.get("code"), row.get("message"),
                                                    row.get("path", "").split("/cases/")[-1]) for row in errors)
                self.check(audit.checks == expected["checks"] and canonical(audit.errors) == canonical(expected["errors"]),
                           "verifier_history_replay", "Fresh retained-validator replay differs from saved preparation outcome", path)
                fresh.append(dict(checks=audit.checks, errors=len(audit.errors)))
            self.verifier_preparation.append(dict(path=name, original_failed_checks=1954,
                                                   original_validator_errors=4, corrected_checks=2058,
                                                   fresh_replays=fresh, dut_failure=False, cases_excluded=False,
                                                   source_reconstruction_disclosed=True))

    def primary_attempt(self, protocol, name):
        directory = safe_path(self.attempts_root, name)
        report = read_json(directory / "result.json")
        bound = self.source_hashes(directory, primary=True)
        self.check(report.get("source_hashes") == bound, "report_sources", "Report and source closure hashes differ", directory)
        for key, expected in (("protocol", protocol), ("status", "passed"),
                              ("hardware_commit", HARDWARE_COMMIT), ("plan_commit", PLAN_COMMIT),
                              ("plan_sha256", PLAN_SHA256), ("official_run", 45102735164),
                              ("clock_hz", 40_000_000), ("live_sources_unchanged", True)):
            self.check(report.get(key) == expected, "primary_identity", f"Unexpected primary {key}", directory)
        generator = "tools/ps2_program.py" if protocol == "ps2" else "tools/wiegand_program.py"
        self.check(generator in bound, "source_closure", "Production protocol generator absent from source closure", directory)
        if report.get("simulator") == "verilator":
            self.check(ADAPTER_PATH in bound and bound.get(ADAPTER_PATH) == self.compatibility_result.get("adapter_sha256"),
                       "adapter_binding", "Primary adapter differs from the independently checked cell adapter", directory)
            adapter = dict(path=ADAPTER_PATH, sha256=bound.get(ADAPTER_PATH), amendment_commit=AMENDMENT_COMMIT,
                           amendment_sha256=AMENDMENT_SHA256,
                           compatibility_receipt_sha256=self.compatibility_result.get("receipt_sha256"))
            self.check(report.get("functional_adapter") == adapter, "adapter_receipt", "Primary adapter declaration differs from checked amendment/cell receipt", directory)
        cases = self.declaration(protocol, report, directory)
        for case in cases.values():
            image = directory / "images" / (case["name"] + ".hex")
            words = [int(line, 16) for line in image.read_text().splitlines() if line.strip()]
            self.check(1 <= len(words) <= 128 and all(0 <= word <= 65535 for word in words),
                       "image_bounds", "Program does not fit the frozen 128-word memory", image)
            self.check(words == case.get("words") and len(words) == case.get("word_count") and sha(image) == case.get("image_sha256"),
                       "image_binding", "Program bytes/count differ from execution declaration", image)
        decoder_path = directory / "sources/experiments/postfreeze_protocols/decode.py"
        spec = importlib.util.spec_from_file_location("buscraft_offline_decoder_" + protocol, decoder_path)
        decoder = importlib.util.module_from_spec(spec)
        previous_bytecode = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec.loader.exec_module(decoder)
        finally:
            sys.dont_write_bytecode = previous_bytecode
        decode = decoder.decode_ps2 if protocol == "ps2" else decoder.decode_wiegand
        bench = (directory / "sources/experiments/postfreeze_protocols/bench.v").read_text()
        loader = (directory / "sources/experiments/hx711_timing/loader_tasks.vh").read_text()
        self.check(not re.search(r"\bdut\s*\.", bench + loader), "public_loader", "Fixture accesses DUT internals", directory)
        self.check("$sdf_annotate" not in bench, "gate_mode", "Application fixture annotates SDF", directory)
        gate_compile = self.compile_receipt(directory, "gates", report, bound)
        self.check(gate_compile.get("returncode") == 0 and "-DFUNCTIONAL" in gate_compile.get("command", []),
                   "gate_compile", "Functional gate compilation did not pass", directory)
        if report.get("simulator") == "verilator":
            self.check(any(str(argument).endswith("/" + ADAPTER_PATH) for argument in gate_compile.get("command", [])),
                       "adapter_compile", "Declared functional adapter was not included in gate compilation", directory)
        rtl_compile = self.compile_receipt(directory, "rtl", report, bound)
        self.check(rtl_compile.get("returncode") == 0, "rtl_compile", "RTL compilation did not pass", directory)
        results = report.get("results", [])
        selected = {(case, engine, model) for case in cases for engine in (0, 1) for model in ("rtl", "gates")}
        observed = [(row.get("case"), row.get("engine"), row.get("model")) for row in results]
        self.check(len(observed) == len(set(observed)) and set(observed) == selected,
                   "run_matrix", "Primary run matrix is incomplete or contains duplicates", directory)
        traces = {}
        counts = dict(runs=len(results), passed=0, limitations=0, failed=0, rtl_gate_mismatches=0)
        for record in results:
            case = cases.get(record.get("case"))
            if case is None:
                continue
            key = (record["case"], record["engine"], record["model"])
            case_dir = directory / "cases" / f"{key[0]}-engine{key[1]}-{key[2]}"
            saved = read_json(case_dir / "result.json")
            self.check(record == saved, "case_receipt", "Per-case receipt differs from aggregate report", case_dir)
            self.check(record.get("protocol") == protocol and record.get("kind") == case.get("kind") and
                       record.get("image_sha256") == case.get("image_sha256") and
                       record.get("word_count") == case.get("word_count") and record.get("returncode") == 0,
                       "case_binding", "Execution case/image binding differs", case_dir)
            if report.get("simulator") == "verilator":
                self.check(record.get("functional_adapter") == (adapter if record.get("model") == "gates" else None),
                           "adapter_receipt", "Per-case simulator adapter use was not declared correctly", case_dir)
            raw = case_dir / "pins.csv"
            self.check(sha(raw) == record.get("trace_sha256"), "trace_hash", "Raw trace hash differs from receipt", raw)
            rows = trace_rows(raw)
            traces[key] = rows
            self.check(any(row[5] == 1 and row[6] == 1 for row in rows),
                       "trace_complete", "Capture has no completed active horizon", raw)
            actual = decode(raw)
            stored = read_json(case_dir / "decoded.json")
            self.check(normalized_decode(actual) == normalized_decode(stored) == normalized_decode(record.get("decoded", {})),
                       "independent_decode", "Fresh raw-pin decoding differs from stored decode", case_dir)
            final = re.findall(r"FINAL .* uo=(\d+) running=(\d+) paused_or_done=(\d+) fault=(\d+)",
                               (case_dir / "simulation.log").read_text())
            self.check(len(final) == 1, "public_status", "Expected one final public-status observation", case_dir)
            status = dict(zip(("uo", "running", "paused_or_done", "fault"), map(int, final[-1]))) if final else {}
            self.check(status == record.get("public_final_status") and status.get("fault") == 0,
                       "public_fault", "Public fault asserted or public status receipt differs", case_dir)
            errors = actual.get("errors", [])
            self.check(status.get("paused_or_done") == 1 and actual.get("final_released") is True and
                       actual.get("final_idle") is True,
                       "finite_completion", "Every case must finish publicly paused/done with both outputs released and idle", case_dir)
            forbidden = {"pin_resolution", "driven_high", "other_driven", "empty_capture", "active_segments",
                         "final_idle", "final_release"}
            self.check(not any(error in forbidden or error.startswith("capture_") for error in errors),
                       "electrical_contract", "Protocol rejection cannot mask malformed capture or electrical-contract errors", case_dir)
            if case.get("kind") == "good":
                self.check(actual.get("valid") is True and errors == [] and record.get("status") == "passed" and
                           status.get("paused_or_done") == 1,
                           "good_case", "Declared good case failed independent conformance or completion", case_dir)
                if protocol == "ps2":
                    self.check(actual.get("byte") == case["byte"], "decoded_value", "Decoded PS/2 byte differs", case_dir)
                else:
                    self.check((actual.get("facility"), actual.get("credential_id")) == (case["facility"], case["credential_id"]),
                               "decoded_value", "Decoded Wiegand fields differ", case_dir)
                    if (case["facility"], case["credential_id"]) == (170, 31527):
                        self.check(actual.get("bit_string") == "11010101001111011001001110",
                                   "vendor_example", "Wiegand bits differ from published XPR example", case_dir)
                counts["passed"] += 1
            elif case.get("kind") == "bad":
                if protocol == "ps2":
                    wanted = {"parity": {"parity"}, "stop": {"stop"},
                              "timing": {"clock_low_timing", "clock_high_timing"}}[case["defect"]]
                    allowed = wanted
                else:
                    family = wiegand_defect(case.get("defect"))
                    wanted = {"leading_parity": {"leading_parity"}, "trailing_parity": {"trailing_parity"},
                              "truncated": {"pulse_count"}, "simultaneous_low": {"simultaneous_low"},
                              "short_pulse": {"pulse_width_timing"}}.get(family, set())
                    allowed = {"leading_parity": {"leading_parity"}, "trailing_parity": {"trailing_parity"},
                               "truncated": {"pulse_count", "frame_bit_count"},
                               "simultaneous_low": {"simultaneous_low", "pulse_count", "frame_bit_count",
                                                    "pulse_interval_timing", "guideline_pulse_interval"},
                               "short_pulse": {"pulse_width_timing", "guideline_pulse_width"}}.get(family, set())
                    if family == "simultaneous_low":
                        # Firmware enables the second line a few instructions
                        # after the first.  Their overlapping pulses therefore
                        # create distinct closely spaced falling edges, rather
                        # than one idealized simultaneous timestamp.  Permit
                        # the resulting interval errors only where the two
                        # independently captured pulses actually overlap.
                        pulses = actual.get("pulses", [])
                        for left, right in zip(pulses, pulses[1:]):
                            interval = right["start_ps"] - left["start_ps"]
                            if not 1_900_000_000 <= interval <= 2_100_000_000:
                                self.check(left.get("end_ps") is not None and left["end_ps"] > right["start_ps"],
                                           "bad_case_extra_errors", "Overlap control has an interval error unrelated to overlapping pulses", case_dir)
                self.check(actual.get("valid") is False and bool(set(errors) & wanted) and record.get("status") == "passed",
                           "bad_case", "Faulty firmware was not rejected for its specific intended defect", case_dir)
                self.check(set(errors) <= allowed, "bad_case_extra_errors", "Faulty control has additional unexplained rejection errors", case_dir)
                counts["passed"] += 1
            elif protocol == "ps2" and case.get("kind") == "limitation":
                self.check(record.get("status") == "observed-limitation" and bool(record.get("limitation")) and
                           actual.get("valid") is False and bool(set(errors) & {"clock_low_timing", "frame_bit_count"}),
                           "limitation", "Mid-frame inhibition must remain a recorded failure of full PS/2 operation", case_dir)
                counts["limitations"] += 1
            else:
                self.check(False, "case_kind", "Unknown declared case kind", case_dir)
                counts["failed"] += 1
            if protocol == "ps2" and case.get("preinhibit_us"):
                durations = external_clock_low_durations(rows)
                self.check(any(abs(value - 200_000_000) <= 50_000 for value in durations),
                           "host_inhibition", "Pre-frame host Clock inhibition was not 200 us", case_dir)
            if protocol == "ps2" and case.get("midinhibit_us"):
                durations = external_clock_low_durations(rows)
                self.check(any(abs(value - 2_000_000_000) <= 50_000 for value in durations),
                           "host_inhibition", "Mid-frame host Clock inhibition was not 2 ms", case_dir)
        comparisons = []
        for case in cases:
            for engine in (0, 1):
                a, b = traces.get((case, engine, "rtl")), traces.get((case, engine, "gates"))
                if a is None or b is None:
                    self.check(False, "trace_comparison", "Missing RTL/gate comparison input", directory)
                    continue
                equal = a == b
                first = next((index for index, (left, right) in enumerate(zip(a, b)) if left != right), None)
                comparison = dict(case=case, engine=engine, exact_rows_equal=equal,
                                  rows=[len(a), len(b)], first_different_row=first)
                comparisons.append(comparison)
                if not equal:
                    counts["rtl_gate_mismatches"] += 1
                self.check(equal, "trace_comparison", f"RTL/gate rows differ for {case} engine{engine}", directory)
        ordering = lambda row: (row["case"], row["engine"])
        self.check(sorted(comparisons, key=ordering) == sorted(report.get("rtl_gate_comparisons", []), key=ordering),
                   "comparison_receipt", "Fresh RTL/gate comparisons differ from stored results", directory)
        self.check(counts == report.get("counts"), "counts", "Primary counts differ from independently checked matrix", directory)
        self.primary[protocol] = dict(attempt=name, counts=counts, cases=len(cases),
                                      conformance_good=sum(case["kind"] == "good" for case in cases.values()) * 4,
                                      deliberately_rejected=sum(case["kind"] == "bad" for case in cases.values()) * 4,
                                      limitation_observations=counts["limitations"],
                                      decoder_sha256=bound.get("experiments/postfreeze_protocols/decode.py"),
                                      recomputed_rtl_gate_comparisons=comparisons)

    def run(self):
        try:
            self.manifest()
            metadata = read_json(self.root / "packet.json")
            self.check(metadata.get("schema") == "buscraft-postfreeze-protocols-v1", "packet_schema", "Unknown packet schema")
            self.check(metadata.get("plan_commit") == PLAN_COMMIT and metadata.get("plan_sha256") == PLAN_SHA256 and
                       metadata.get("hardware_commit") == HARDWARE_COMMIT and
                       metadata.get("amendment_commit") == AMENDMENT_COMMIT and metadata.get("amendment_sha256") == AMENDMENT_SHA256,
                       "packet_identity", "Packet identities differ from predeclared frozen experiment")
            primaries = metadata["primary_attempts"]
            self.check(set(primaries) == {"ps2", "wiegand"} and len(set(primaries.values())) == 2,
                       "primary_selection", "Two distinct protocol primary attempts are required")
            included = {path.name for path in self.attempts_root.iterdir() if path.is_dir()}
            inventory = metadata["attempts"]
            self.check(included == {row["name"] for row in inventory} and len(included) == len(inventory),
                       "attempt_inventory", "Attempt inventory does not cover saved attempts exactly")
            for row in inventory:
                directory = safe_path(self.attempts_root, row["name"])
                self.source_hashes(directory)
                report = read_json(directory / "result.json") if (directory / "result.json").exists() else {}
                status = report.get("status", "incomplete")
                self.check(row.get("status") == status, "attempt_status", "Attempt status differs from saved receipt", directory)
                self.attempts.append(dict(name=row["name"], status=status, protocol=report.get("protocol"),
                                          primary=row["name"] in primaries.values(), error=report.get("error"),
                                          recorded_counts=report.get("counts")))
            try:
                self.compatibility(metadata)
            except Exception as exc:
                self.check(False, "cell_compatibility_exception", str(exc))
            compatibility_history = []
            for name in metadata.get("cell_compatibility_history", []):
                directory = safe_path(self.root, name)
                report = read_json(directory / "result.json") if (directory / "result.json").exists() else {}
                self.source_hashes(directory, declared=report.get("source_hashes"))
                compatibility_history.append(dict(path=name, status=report.get("status", "incomplete"),
                                                  error=report.get("error")))
            self.compatibility_result["historical_attempts"] = compatibility_history
            for protocol, name in sorted(primaries.items()):
                try:
                    self.primary_attempt(protocol, name)
                except Exception as exc:
                    self.check(False, "primary_exception", f"Cannot verify {protocol} primary: {exc}")
            try:
                self.icarus_crosscheck(metadata)
            except Exception as exc:
                self.check(False, "icarus_crosscheck_exception", str(exc))
            try:
                self.toolchain_after_build(metadata)
            except Exception as exc:
                self.check(False, "toolchain_observation_exception", str(exc))
            try:
                self.verifier_history(metadata)
            except Exception as exc:
                self.check(False, "verifier_history_exception", str(exc))
        except Exception as exc:
            self.check(False, "packet_exception", "Cannot verify packet: " + str(exc))
        other = [row for row in self.attempts if not row["primary"]]
        return dict(status="passed" if not self.errors else "failed", checks=self.checks, errors=self.errors,
                    primary=self.primary, attempts=self.attempts, cell_compatibility=self.compatibility_result,
                    original_icarus_full_frame_crosscheck=self.crosscheck_result,
                    toolchain_after_build=self.toolchain_result,
                    verifier_preparation_history=self.verifier_preparation,
                    other_attempt_counts={"total": len(other),
                                          "failed": sum(row["status"] == "failed" for row in other),
                                          "incomplete": sum(row["status"] in ("preparing", "running", "incomplete") for row in other),
                                          "passed_smoke_or_other": sum(row["status"] == "passed" for row in other)},
                    scope="Offline hash, source-binding and raw-pin decode replay; no simulation, rebuild, SDF, board or silicon measurement")


def verify_packet(path):
    path = Path(path).resolve()
    if path.is_dir():
        if (path / TOP).is_dir() and not (path / "packet.json").exists():
            path = path / TOP
        return Auditor(path).run()
    with tempfile.TemporaryDirectory(prefix="buscraft-offline-protocols-") as temporary:
        directory = Path(temporary)
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise ValueError("Repeated ZIP member name")
            for name in names:
                member = PurePosixPath(name)
                if not member.parts or member.parts[0] != TOP:
                    raise ValueError("ZIP must have one " + TOP + " root")
                safe_path(directory, name)
            archive.extractall(directory)
        return Auditor(directory / TOP).run()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", nargs="?", type=Path, default=Path(__file__).resolve().parent,
                        help="Extracted packet directory or ZIP; defaults to this verifier's directory")
    args = parser.parse_args()
    try:
        result = verify_packet(args.packet)
    except Exception as exc:
        result = dict(status="failed", errors=[dict(code="packet_read", message=str(exc))])
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
