#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent public-wire/native audit for the conditional 84-case gate.

The qualification observer decodes the intervening traffic. The already
reviewed original MCP observer verifies the native phase only after raw
implementation-specific port bindings are checked. Its normalized analysis
view is never represented as an additional simulator execution or raw trace.
"""

import argparse
import copy
import hashlib
import importlib.util
import itertools
import json
import re
from pathlib import Path


HERE = Path(__file__).resolve().parent
PLAN_SHA256 = "9de9c1c701de2488504257006c74116369d40b550a8807a20c34e71c1d98d01b"
ORIGINAL = {
    "audit.py": "ad00611d9d53164c9ce8e931b2cde5b9081d5a40c6b9e3515b3c11c4a4017979",
    "peer.py": "20008bc686f6ad5c282cc01acbf18b9134eca420f6e347d9d2c45906f8c1a0da",
    "native.py": "d6251a4e9943e42a6577a3614e504aaf7bd734ecbf65d11caec506609d087a21",
    "shim.c": "0c0d70cb8ae5bc3323ba26dbc0639ba06ffa9107c40b516fcc316b7b5abcc7f7",
}
QUALIFICATION_AUDIT_SHA256 = "76af838959280c82987e9ab11c2e5608d315600a65f241bc0c7e15ddfd103cba"
KNOWN_QUALIFICATION_AUDITORS = {
    "a25f8f2f1b0e8346bbb2eca97c38dc4198225b512b9209c24cdcb0f34682fe95",
    "dbc96d5d9d5effab3e51e3da95be62280351b6335b3b83982f6cdc891dad6156",
    QUALIFICATION_AUDIT_SHA256,
}
PEER_INITIAL = dict(gpio=0, capture=165, pending=0, previous_input=0, previous_sda=1,
                    previous_scl=1, sda_low=False, mode="idle", purpose="address", pointer=0,
                    bits=0, value=0, ack_seen=False, next_purpose=None, tx_value=0,
                    master_ack=0, events=[])


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def validate_raw_rows(rows, implementation):
    require(rows and all(a["t_ps"] < b["t_ps"] for a, b in zip(rows, rows[1:])),
            "missing or nonchronological public rows")
    host = rows[0]["ui_in"], rows[0]["host"]
    for row in rows:
        for name in ("sda", "scl", "gpa0", "irq_n", "rst_n", "ena"):
            require(type(row[name]) is int and row[name] in (0, 1), "nonbinary public line")
        require(row["rst_n"] == row["ena"] == 1, "reset/enable changed after arming")
        require((row["ui_in"], row["host"]) == host, "host mutation after arming")
        require(row["output_mask"] == 4, "event ownership lost or bus/IRQ driven")
        require(row["gpa0"] == (row["output_value"] >> 2) & 1, "input event not ASIC-driven")
        resolved = row["sda"] | row["scl"] << 1 | row["gpa0"] << 2 | row["irq_n"] << 3
        if implementation == "ours":
            require(row["uio_in"] == resolved << 4 | row["host"], "ours raw input binding changed")
            require(row["uio_oe"] == 0x48 and row["uio_out"] >> 4 == row["output_value"],
                    "ours raw output binding changed")
            require(row["uo_out"] & 0xF0 == 0x10, "ours public status is not healthy running")
        else:
            require(row["uio_in"] == resolved and row["ui_in"] == row["host"],
                    "Tempo raw input binding changed")
            require(row["uio_oe"] == 4 and row["uio_out"] & 15 == row["output_value"],
                    "Tempo raw output binding changed")
            require(row["uo_out"] & 128 == 0, "Tempo public fault flag asserted")
    return host


def normalized_native(case):
    """Build a clearly marked analysis view for the old observer's pin API.

    Actual controller, peer and native IPC timestamps remain unchanged.
    This adjusts only the observed phase's start and public port packaging.
    Raw port ownership and errors must already have passed validation.
    """
    result = copy.deepcopy(case)
    result["pin_rows"] = copy.deepcopy(case["native_rows"])
    result["begin_ps"] = result["armed_ps"] = case["handoff_ps"]
    for row in result["pin_rows"]:
        resolved = row["sda"] | row["scl"] << 1 | row["gpa0"] << 2 | row["irq_n"] << 3
        row["uio_in"] = resolved << 4
        row["uio_out"] = row["output_value"] << 4
        row["uio_oe"] = 0x48
    result["end_status"] = dict(running=1, done=0, fault=0, error=0, paused=0)
    return result


def native_sources(directory, manifest, old):
    native = json.loads((directory / "native/manifest.json").read_text())
    for variant, (revision, source_hash, excerpt_hash) in old.UPSTREAM.items():
        path, record = directory / "native" / variant, native["variants"][variant]
        require(record["revision"] == revision and record["returncode"] == 0,
                "wrong Linux revision or failed native compile")
        require(sha(path / "source.c") == record["source_sha256"] == source_hash,
                "Linux source changed")
        require(sha(path / "handler.inc") == record["excerpt_sha256"] == excerpt_hash,
                "native handler excerpt changed")
        require((path / "handler.inc").read_bytes() in (path / "source.c").read_bytes(),
                "handler is not an unchanged contiguous excerpt")
        require(sha(path / "shim.c") == record["shim_sha256"] == ORIGINAL["shim.c"],
                "transport/mutex/service shim changed")
        require(sha(path / "LICENSE.GPL-2.0") == record["license_sha256"] ==
                "f6b78c087c3ebdf0f3c13415070dd480a3f35d8fc76f3d02180a407c1c812f79",
                "GPL source license binding changed")


def audit_case(case, implementation, recipe, observer, old):
    rows, prefix, native = case["pin_rows"], case["prefix_rows"], case["native_rows"]
    validate_raw_rows(rows, implementation)
    require(prefix and native and prefix[-1] == native[0], "handoff boundary is not shared")
    boundary = len(prefix) - 1
    require(rows[:boundary + 1] == prefix and rows[boundary:] == native,
            "prefix/native views omit or change whole-case observations")
    require(rows[0]["t_ps"] == case["begin_ps"] == case["armed_ps"] and
            rows[-1]["t_ps"] == case["end_ps"], "whole-case arming/end boundary changed")
    require(native[0]["t_ps"] == case["handoff_ps"], "wrong native start boundary")
    require(case["arm_command_end_ps"] < case["armed_ps"] <= case["prefix_begin_ps"] < case["handoff_ps"],
            "arm/prefix/handoff chronology changed")
    require(case["end_ps"] - case["armed_ps"] < 4095 * 256 * 50000,
            "whole-case duration exceeds original core watchdog")
    require(case["model_initial"] == case["model_at_handoff"] == PEER_INITIAL,
            "preconstructed peer changed or was reseeded across prefix")
    require(all(r["peer_connected"] == 0 for r in prefix[:-1]) and
            all(r["peer_connected"] == 1 for r in native), "peer connection is not one idle handoff")
    for row in prefix:
        require(row["gpa0"] == row["event"] == row["peer_sda_low"] == row["peer_irq_low"] == 0,
                "prefix generated an event or touched peer outputs")
        require(row["irq_n"] == 1 and row["sda"] == row["controller_drive"] & 1 and
                row["scl"] == (row["controller_drive"] >> 1) & 1,
                "prefix wire resolution changed")
    require(native[0]["sda"] == native[0]["scl"] == native[0]["irq_n"] == 1 and
            native[0]["gpa0"] == 0, "handoff was not idle with no event")
    frames = observer.decode(prefix)
    observer.check_frame_identity(frames, recipe, case["spec"]["prefix"], False)
    half = case["spec"]["half_period_clocks"] * 50000
    phase = case["spec"]["phase_ns"] * 1000
    if frames:
        require(1 <= frames[0]["begin_ps"] - case["prefix_begin_ps"] - 20_000_000 - phase <= 2,
                "prefix phase differs from declared source phase")
        for i, frame in enumerate(frames):
            require(abs(frame["pulses"][0]["rise_ps"] - frame["begin_ps"] - 2 * half) <= 1,
                    "prefix START timing changed")
            for j, pulse in enumerate(frame["pulses"]):
                require(abs(pulse["fall_ps"] - pulse["rise_ps"] - half) <= 1,
                        "prefix SCL HIGH timing changed")
                if j:
                    require(abs(pulse["rise_ps"] - frame["pulses"][j - 1]["fall_ps"] - half) <= 1,
                            "prefix SCL LOW timing changed")
            require(abs(frame["end_ps"] - frame["pulses"][-1]["fall_ps"] - 2 * half) <= 1,
                    "prefix STOP/repeated START timing changed")
            if i:
                require(frames[i - 1]["terminated_by"] == "restart" and
                        frames[i - 1]["end_ps"] == frame["begin_ps"],
                        "prefix frame continuation changed")
        require(0 <= case["handoff_ps"] - frames[-1]["end_ps"] - 11 * half <= 2,
                "prefix final idle hold changed")
    else:
        require(case["handoff_ps"] - case["prefix_begin_ps"] == 20_000_000 + phase + 10 * half + 2,
                "idle prefix duration changed")
    require(all(r["gpa0"] == r["event"] for r in native), "native event aliases disagree")
    analysis = normalized_native(case)
    result = old.audit_case(analysis)
    # Phase is relative to a fixed public-clock epoch, never to an earlier
    # prefix/handler completion that itself already includes the phase. The
    # first native fixture revision accidentally added phase twice; its
    # passing functional outcomes do not establish two-phase coverage.
    epoch = case["arm_command_end_ps"] + 1
    require(case.get("controller_epoch_ps") == epoch,
            "missing or changed fixed controller/core epoch")
    for transfer in case["transfers"]:
        first_tick = transfer["first_controller_tick_ps"]
        require(transfer["begin_ps"] <= first_tick < transfer["begin_ps"] + 50000 and
                (first_tick - epoch - phase) % 50000 == 0,
                "controller first step is not on the declared fixed phase grid")
    native_frames, _ = old.decode(native)
    offsets, residues = set(), set()
    for frame in native_frames:
        for pulse in frame["pulses"]:
            for edge in (pulse["rise_ps"], pulse["fall_ps"]):
                offset = (edge - epoch - phase) % 50000
                offsets.add(offset)
                residues.add((edge - epoch) % 50000)
                require(offset == 2, "native wire edge does not match declared fixed clock phase")
    result.update(status="passed", prefix=case["spec"]["prefix"],
                  prefix_frames=len(frames), prefix_pin_rows=len(prefix),
                  whole_case_pin_rows=len(rows), prefix_to_native_no_reset=True,
                  controller_epoch_ps=epoch, observed_phase_ps=phase,
                  observation_offset_ps=sorted(offsets),
                  native_edge_phase_residues_ps=sorted(residues),
                  normalized_analysis_only=True)
    return result


def audit(directory):
    directory = Path(directory).resolve()
    require(sha(HERE / "audit.py") == QUALIFICATION_AUDIT_SHA256, "qualification observer source changed")
    observer = module(HERE / "audit.py", "robust_qualification_observer")
    require(sha(directory / "plan.json") == PLAN_SHA256, "frozen plan changed")
    plan = json.loads((directory / "plan.json").read_text())
    manifest = json.loads((directory / "source-manifest.json").read_text())
    for name, value in manifest.items():
        path = Path(name)
        require(not path.is_absolute() and ".." not in path.parts, "unsafe source snapshot path")
        require(sha(directory / "source" / path) == value, "source snapshot hash mismatch: " + name)
    for name, value in ORIGINAL.items():
        require(manifest.get("experiments/mcp23017_autonomous/" + name) == value,
                "original autonomous component changed: " + name)
    old = module(directory / "source/experiments/mcp23017_autonomous/audit.py", "original_mcp_observer")
    matrix = json.loads((directory / "matrix.json").read_text())
    implementation = matrix["implementation"]
    require(implementation in ("ours", "tempo"), "unknown implementation")
    required = observer.PRODUCTION if implementation == "ours" else {"vendor/src/" + n: h for n, h in observer.TEMPO.items()}
    for name, value in required.items():
        require(manifest.get(name) == value, "production RTL changed: " + name)
    execution = json.loads((directory / "execution.json").read_text())
    finish = json.loads((directory / "finish.json").read_text())
    require(execution["status"] == "simulation_complete" and execution["suite_passed"] is True and
            execution["returncode"] == 0 and finish == dict(returncode=0, sources_unchanged=True),
            "native simulation or source preservation failed")
    require(execution["implementation"] == implementation and execution["cases"] == 84,
            "execution identity or size mismatch")
    expected_sources = (["src/programmable_output.v", "src/project.v"] if implementation == "ours" else list(required))
    require(execution["compiled_sources"] == expected_sources, "unexpected production compile inputs")
    top = "tt_um_stephen_ebert_protocol" if implementation == "ours" else "tt_um_protocol_emulator"
    wrapper = ("`timescale 1ps/1ps\nmodule tb;\nreg clk,rst_n,ena;reg[7:0]ui_in,uio_in;"
               "wire[7:0]uo_out,uio_out,uio_oe;\n" + top + " dut(.*);\nendmodule\n")
    require((directory / "tb.v").read_text() == wrapper, "wrapper adds behavior beyond public ports")
    makefile = (directory / "Makefile").read_text().splitlines()
    require("VERILOG_SOURCES=" + " ".join("/work/" + s for s in expected_sources) +
            " /out/tb.v" in makefile, "actual Makefile source inputs changed")
    bench = (directory / "source/experiments/robust_trigger/native_bench.py").read_text()
    accessed = set(re.findall(r"\bdut\.([a-zA-Z_][a-zA-Z_0-9]*)", bench))
    require(accessed <= {"clk", "rst_n", "ena", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe"},
            "bench accesses internal DUT state")
    image = json.loads((directory / "image.json").read_text())
    command = json.loads((directory / "command.json").read_text())
    require(image["Os"] == "linux" and image["Architecture"] == "arm64" and image["Id"] in command,
            "runtime image identity mismatch")
    require(command[command.index("--network") + 1] == "none" and "--read-only" in command,
            "native runtime was not offline with a read-only root")
    gate = json.loads((directory / "gate-plan.json").read_text())
    require(gate["status"] == "declared_before_execution" and gate["plan_sha256"] == PLAN_SHA256 and
            gate["implementation"] == implementation and gate["cases"] == 84 and
            gate["clock_hz"] == (20000000 if implementation == "ours" else 50000000) and
            gate["controller_step_ps"] == 50000, "preexecution gate identity changed")
    qualification = json.loads((directory / "qualification-audit.json").read_text())
    qualified_firmware = json.loads((directory / "qualification-firmware.json").read_text())
    require(gate["qualification_audit_sha256"] == sha(directory / "qualification-audit.json") and
            gate["qualification_firmware_sha256"] == sha(directory / "qualification-firmware.json") ==
            qualification["firmware_sha256"], "qualified evidence binding changed")
    require(qualification["status"] == "passed" and qualification["passed_cases"] == 112 and
            qualification["failed_cases"] == 0 and qualification["implementation"] == implementation and
            qualification["plan_sha256"] == PLAN_SHA256 and
            qualification["auditor_sha256"] in KNOWN_QUALIFICATION_AUDITORS,
            "conditional qualification gate did not pass")
    require(matrix["recipe"] == next(r for r in plan["recipes"] if r["id"] == "mcp"), "native recipe changed")
    program = matrix["program"]
    require(program == qualified_firmware["mcp"] and program["program_sha256"] == gate["program_sha256"],
            "native program differs from qualified recipe image")
    bare = {k: v for k, v in program.items() if k != "program_sha256"}
    require(hashlib.sha256(json.dumps(bare, sort_keys=True).encode()).hexdigest() == program["program_sha256"],
            "qualified recipe image hash mismatch")
    cases = json.loads((directory / "observations.json").read_text())
    expected = set(itertools.product(plan["prefixes"], old.VARIANTS, (100, 26), (0, 25)))
    actual = [(c["spec"]["prefix"], c["spec"]["variant"], c["spec"]["half_period_clocks"], c["spec"]["phase_ns"])
              for c in cases]
    require(len(cases) == len(set(actual)) == 84 and set(actual) == expected,
            "missing, duplicated or changed native matrix")
    require([c["spec"] for c in cases] == matrix["cases"], "observation identities differ from pre-run matrix")
    require(all(c["spec"]["condition"] == "during_intfb" and c["spec"]["implementation"] == implementation for c in cases),
            "wrong native case condition/implementation")
    native_sources(directory, manifest, old)
    results = []
    for case in cases:
        try:
            results.append(audit_case(case, implementation, matrix["recipe"], observer, old))
        except (ValueError, KeyError, IndexError, TypeError) as error:
            results.append(dict(id=case["spec"]["id"], status="failed", error=str(error)))
    passed = sum(r["status"] == "passed" for r in results)
    good = [r for r in results if r["status"] == "passed"]
    artifacts = ("plan.json", "matrix.json", "gate-plan.json", "qualification-audit.json",
                 "qualification-firmware.json", "source-manifest.json", "observations.json",
                 "execution.json", "finish.json", "command.json", "image.json", "tb.v",
                 "Makefile", "simulation.log", "results.xml", "native/manifest.json")
    return dict(schema="robust-trigger-native-independent-audit-v2",
                status="passed" if passed == 84 else "failed", implementation=implementation,
                passed_cases=passed, failed_cases=84 - passed,
                decoded_register_reads=sum(r["decoded_reads"] for r in good),
                whole_case_public_rows=sum(r["whole_case_pin_rows"] for r in good),
                native_public_rows=sum(r["pin_rows"] for r in good),
                latency_ps_range=[min(r["trigger_to_event_ps"] for r in good),
                                  max(r["trigger_to_event_ps"] for r in good)] if good else None,
                actual_native_edge_phase_residues_ps={str(phase): sorted({residue for r in good
                    if r["phase_ns"] * 1000 == phase for residue in r["native_edge_phase_residues_ps"]})
                    for phase in (0, 25000)},
                auditor_sha256=sha(__file__), qualification_observer_sha256=QUALIFICATION_AUDIT_SHA256,
                native_observer_sha256=ORIGINAL["audit.py"],
                artifact_sha256={n: sha(directory / n) for n in artifacts}, results=results,
                limitations=["Prefix replies are deterministic wire stimulus; the real bounded peer is bus-isolated until idle handoff.",
                             "The peer is preconstructed and checked unchanged; no reset or state restoration occurs at handoff.",
                             "Native handler excerpts use the unchanged explicit C transport/mutex/service shim, not a running Linux kernel.",
                             "Normalization is an analysis-only port representation after raw-port validation; all times and native IPC remain actual records.",
                             "No analog, fabricated-silicon, SDF, developer-productivity or overall-superiority result is inferred."])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    destination = args.output or args.directory / "native-audit.json"
    require(not destination.exists(), "refusing to overwrite an existing native audit")
    report = audit(args.directory)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "implementation", "passed_cases", "failed_cases")}))
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
