#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent raw-wire oracle and evidence audit for bounded witness reduction.

The target defect was found by source inspection and directed testing. Reduction
is a known technique; this observer preserves the measured second-address-bit
fault signature instead of accepting arbitrary failures. It imports no compiler,
stimulus generator, simulation bench or reducer.
"""
import argparse
import copy
import csv
import hashlib
import importlib.util
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIFETIME_OBSERVER = "experiments/transaction_lifetime/audit.py"
LIFETIME_OBSERVER_SHA = "22f8dff77bff4a711a8bd8e058acd7a1f5836bd0c7263d1ea1d09d1365c63127"
RECIPE = dict(id="mcp", address=32, pointer=14, data_byte=1, fall_in_byte=3, output_pin=2, output_level=1)
HALF, PHASE = 5_000_000, 0
PLAN_SHA256 = "29a122d2c6cc0394042ad848fc13343a73a8887f54ee67009b5813432acbd3f6"
PROGRAMS = {
    "original": (61, "088a76b03b45abb249685d78fde07d0880be8eae28de1f29ee9b70f0b2311cae"),
    "repaired": (64, "2871ad9dde2a1f9d5f7771623e27d781a74b24905dd3aa0786b17ae79aeb0dd6"),
}
PRESERVED = {
    "src/project.v": "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
    "experiments/robust_trigger/program.py": "1d21251834313cff74a41af0066395ca858efffee79c8f062fdcd9ca855f032c",
    "experiments/robust_trigger/run.py": "6b4d3f4565414b918eb0befa73ad5c94f1902a92a9b88a7d5973cad930f09df8",
    "experiments/robust_trigger/stimulus.py": "f53093fad50e1153443ea53c2038fd9b4a1cf156b2b43ecd9c60e29abd7f4f8a",
    "experiments/transaction_lifetime/program.py": "44afae9333b29252052ca53b70657fc6bf75f0590a18265cf82bba3f61d39bee",
    "tools/protocol_program.py": "34f2ccd64301666c9edc547b50023127f4a7ea2cdf6b378d28c0d5195b160c56",
    "tools/uart_program.py": "17ea53e92102eb2ea312ca3022d5b11db229e1e68b20dde2fb0e62e954cfcb64",
    "test/test_programmable_output.py": "8cbcb2ce30e0adc11169c13f26fe96317df033ac67530716dfc3e5308b0346b6",
    LIFETIME_OBSERVER: LIFETIME_OBSERVER_SHA,
    "experiments/witness_reduction/plan.json": PLAN_SHA256,
}
ROW_FIELDS = ("t_ps", "sda", "scl", "event", "irq_n", "stimulus_drive", "output_mask",
              "output_value", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe", "rst_n", "ena", "host")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def load_decoder():
    path = ROOT / LIFETIME_OBSERVER
    require(sha(path) == LIFETIME_OBSERVER_SHA, "original independent decoder changed")
    spec = importlib.util.spec_from_file_location("witness_lifetime_decoder", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.decode


decode = load_decoder()


def canonical_actions(actions):
    """Check the deliberately small grammar without consulting the generator."""
    require(type(actions) is list, "actions are not a list")
    result = []
    for action in actions:
        require(type(action) is dict and action.get("kind") in ("read", "probe"), "unknown action")
        kind = action["kind"]
        require(type(action.get("address")) is int and 8 <= action["address"] <= 119, "outside ordinary 7-bit address scope")
        if kind == "probe":
            require(set(action) == {"kind", "address"}, "extra probe field")
        else:
            require(set(action) == {"kind", "address", "pointer", "data"}, "read fields changed")
            require(type(action["pointer"]) is int and 0 <= action["pointer"] <= 255, "invalid pointer")
            require(type(action["data"]) is list and action["data"] in ([0], [0, 0]) and
                    all(type(value) is int for value in action["data"]), "undeclared data fixture")
        result.append(copy.deepcopy(action))
    return result


def expected_frames(actions):
    frames = []
    for index, action in enumerate(actions):
        address = action["address"]
        if action["kind"] == "probe":
            frames.append(dict(bytes=[address << 1], acks=[1], terminated_by="stop", action=index))
        else:
            frames.append(dict(bytes=[address << 1, action["pointer"]], acks=[0, 0], terminated_by="restart", action=index))
            data = action["data"]
            frames.append(dict(bytes=[address << 1 | 1] + data, acks=[0] * len(data) + [1], terminated_by="stop", action=index))
    return frames


def validate_rows(rows):
    require(type(rows) is list and len(rows) >= 2 and rows[0]["t_ps"] == 0, "missing arming/final boundary")
    require(all(type(row["t_ps"]) is int for row in rows) and
            all(a["t_ps"] < b["t_ps"] for a, b in zip(rows, rows[1:])), "nonchronological timestamps")
    require(rows[0]["sda"] == rows[0]["scl"] == rows[0]["irq_n"] == 1 and rows[0]["event"] == 0, "initial state differs")
    host = rows[0]["host"], rows[0]["ui_in"]
    for row in rows:
        require(set(row) == set(ROW_FIELDS), "raw public-row fields differ")
        require(all(type(row[key]) is int and row[key] in (0, 1)
                    for key in ("sda", "scl", "event", "irq_n", "rst_n", "ena")), "nonbinary line")
        require(all(type(row[key]) is int and 0 <= row[key] <= 255
                    for key in ("ui_in", "uio_in", "uo_out", "uio_out", "uio_oe")), "invalid raw port")
        require(row["rst_n"] == row["ena"] == 1 and (row["host"], row["ui_in"]) == host, "host/reset/enable changed")
        require(row["output_mask"] == 4 and 0 <= row["output_value"] <= 15, "output ownership changed")
        require(row["stimulus_drive"] in (8, 9, 10, 11) and row["sda"] == row["stimulus_drive"] & 1 and
                    row["scl"] == row["stimulus_drive"] >> 1 & 1, "external bus resolution changed")
        require(row["event"] == row["output_value"] >> 2 & 1 and row["irq_n"] == 1, "event/IRQ binding changed")
        resolved = row["sda"] | row["scl"] << 1 | row["event"] << 2 | row["irq_n"] << 3
        require(row["uio_in"] == resolved << 4 | row["host"] and row["uio_oe"] == 0x48 and
                row["output_value"] == row["uio_out"] >> 4, "raw engine port binding differs")
        require(row["uo_out"] & 0xF0 == 0x10, "engine halted, faulted, paused or signaled loader error")


def classify(rows, actions, recipe, half_period_ps, phase_ps):
    """Return same_fault/pass/other_failure/invalid and independently decoded evidence.

    Invalid means the offered legal grammar, raw pins, cadence or framing did
    not validate. Other_failure is a valid trace whose one-shot event contract
    fails without the narrowly declared stale-counter signature.
    """
    try:
        actions = canonical_actions(actions)
        require(recipe == RECIPE and half_period_ps == HALF and phase_ps == PHASE, "outside frozen recipe/rate/phase")
        validate_rows(rows)
        frames = decode(rows)
        wanted = expected_frames(actions)
        signature = lambda f: {key: f[key] for key in ("bytes", "acks", "terminated_by")}
        require([signature(f) for f in frames] == [signature(f) for f in wanted], "decoded transcript differs from grammar actions")
        half = half_period_ps
        if frames:
            require(frames[0]["begin_ps"] == 20_000_001 + phase_ps, "first START timing changed")
            for index, frame in enumerate(frames):
                pulses = frame["pulses"]
                require(pulses[0]["rise_ps"] - frame["begin_ps"] == 2 * half, "START hold changed")
                for i, pulse in enumerate(pulses):
                    require(pulse["fall_ps"] - pulse["rise_ps"] == half, "SCL high time changed")
                    if i:
                        require(pulse["rise_ps"] - pulses[i - 1]["fall_ps"] == half, "SCL low time changed")
                require(frame["end_ps"] - pulses[-1]["fall_ps"] == 2 * half, "framing setup changed")
                clock_edges = [(b["t_ps"], b["scl"]) for a, b in zip(rows, rows[1:])
                               if a["scl"] != b["scl"] and frame["begin_ps"] < b["t_ps"] < frame["end_ps"]]
                expected_edges = [(frame["begin_ps"] + half, 0)]
                for pulse in pulses:
                    expected_edges.extend(((pulse["rise_ps"], 1), (pulse["fall_ps"], 0)))
                expected_edges.append((pulses[-1]["fall_ps"] + half, 1))
                require(clock_edges == expected_edges, "START/framing clock cadence changed")
                if index:
                    previous = frames[index - 1]
                    require(frame["begin_ps"] - previous["end_ps"] ==
                            (0 if previous["terminated_by"] == "restart" else 5 * half), "inter-action spacing changed")
            require(rows[-1]["t_ps"] == frames[-1]["end_ps"] + 11 * half + 1, "final idle boundary changed")
        else:
            require(rows[-1]["t_ps"] == 20_000_000 + phase_ps + 10 * half + 2, "empty-history duration changed")
        require(rows[-1]["sda"] == rows[-1]["scl"] == 1, "final bus is not idle")
    except (ValueError, KeyError, IndexError, TypeError) as error:
        return dict(classification="invalid", legal_i2c=False, reason=str(error))

    rises = [b["t_ps"] for a, b in zip(rows, rows[1:]) if a["event"] == 0 and b["event"] == 1]
    falls = [b["t_ps"] for a, b in zip(rows, rows[1:]) if a["event"] == 1 and b["event"] == 0]
    action_frames = [[index for index, f in enumerate(wanted) if f["action"] == action] for action in range(len(actions))]
    complete_targets = [i for i, a in enumerate(actions) if a["kind"] == "read" and a["address"] == recipe["address"] and
                        a["pointer"] == recipe["pointer"] and len(a["data"]) > recipe["data_byte"]]
    expected_window, expected_action = None, None
    if complete_targets:
        expected_action = complete_targets[0]
        pulses = frames[action_frames[expected_action][-1]]["pulses"]
        edge = 9 + recipe["data_byte"] * 9 + recipe["fall_in_byte"] - 1
        expected_window = [pulses[edge]["fall_ps"], pulses[edge + 1]["rise_ps"]]
    should_fire = expected_window is not None
    failures = []
    if len(rises) != int(should_fire):
        failures.append("wrong_event_count")
    if falls:
        failures.append("event_not_persistent")
    if rows[-1]["event"] != int(should_fire):
        failures.append("wrong_final_event_level")
    if should_fire and len(rises) == 1 and not expected_window[0] < rises[0] < expected_window[1]:
        failures.append("event_outside_first_complete_target_window")
    result = dict(classification="pass" if not failures else "other_failure", legal_i2c=True,
        failures=failures, event_rises_ps=rises, event_falls_ps=falls, expected_target_action=expected_action,
        expected_window_ps=expected_window, final_event=rows[-1]["event"], public_rows=len(rows),
        action_count=len(actions), clocked_bits=sum(len(f["pulses"]) for f in frames),
        frames=[dict(action=w["action"], begin_ps=f["begin_ps"], end_ps=f["end_ps"], **signature(f))
                for f, w in zip(frames, wanted)], fault_signature=None)
    if failures and len(rises) == 1 and not falls and rows[-1]["event"] == 1:
        event = rises[0]
        for i in range(1, len(actions)):
            previous, following = actions[i - 1], actions[i]
            short_target = previous["kind"] == "read" and previous["address"] == recipe["address"] and \
                previous["pointer"] == recipe["pointer"] and previous["data"] == [0]
            unrelated = following["kind"] == "probe" or following["address"] != recipe["address"] or \
                following.get("pointer") != recipe["pointer"]
            preceding = frames[action_frames[i - 1][-1]]
            address_frame = frames[action_frames[i][0]]
            window = [address_frame["pulses"][1]["fall_ps"], address_frame["pulses"][2]["rise_ps"]]
            if short_target and unrelated and preceding["end_ps"] < event and window[0] < event < window[1]:
                # Any earlier complete target would require its own prior event;
                # that is a different failure even if this later pulse matches.
                if expected_window is not None and expected_window[0] < event:
                    continue
                result["classification"] = "same_fault"
                result["fault_signature"] = dict(name="short_read_stale_counter_second_address_bit",
                    short_read_action=i - 1, following_action=i, following_kind=following["kind"],
                    preceding_stop_ps=preceding["end_ps"], event_ps=event,
                    address_frame_index=action_frames[i][0], address_bit_number=2, event_window_ps=window,
                    event_latency_ps=event - window[0], no_earlier_event=True)
                break
    return result


def size(actions):
    """Count clocked wire bits, independently of the reducer's cost function."""
    actions = canonical_actions(actions)
    return dict(clocked_bits=sum(9 if a["kind"] == "probe" else 9 * (3 + len(a["data"]))
                                 for a in actions), actions=len(actions),
                frames=sum(1 if a["kind"] == "probe" else 2 for a in actions))


def key(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def size_tuple(actions):
    result = size(actions)
    return result["clocked_bits"], result["actions"]


def neighbors(actions):
    """Independently enumerate exactly the frozen single-operation relation."""
    actions = canonical_actions(actions)
    candidates = []
    for i in range(len(actions)):
        candidates.append((dict(kind="delete", index=i), actions[:i] + actions[i + 1:]))
    for i, action in enumerate(actions):
        if action["kind"] == "read" and len(action["data"]) == 2:
            changed = copy.deepcopy(actions)
            changed[i]["data"] = changed[i]["data"][:-1]
            candidates.append((dict(kind="shorten", index=i), changed))
        if action["kind"] == "read":
            changed = copy.deepcopy(actions)
            changed[i] = dict(kind="probe", address=action["address"])
            candidates.append((dict(kind="probe", index=i), changed))
    require(all(size_tuple(candidate) < size_tuple(actions) for _, candidate in candidates),
            "auditor generated a nondecreasing neighbor")
    return candidates


def contained(directory, relative):
    require(type(relative) is str, "artifact path is not text")
    path = Path(relative)
    require(not path.is_absolute() and bool(path.parts) and ".." not in path.parts, "unsafe artifact path")
    resolved = (directory / path).resolve()
    require(directory.resolve() in resolved.parents, "artifact escapes its run")
    return resolved


def nonnegative_number(value, label):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0, label + " is invalid")


def provenance(directory):
    require(sha(directory / "plan.json") == PLAN_SHA256, "frozen plan changed")
    plan, manifest = read(directory / "plan.json"), read(directory / "source-manifest.json")
    require(type(manifest) is dict and manifest, "empty source snapshot")
    snapshot = directory / "source"
    require({str(p.relative_to(snapshot)) for p in snapshot.rglob("*") if p.is_file()} == set(manifest),
            "source snapshot has missing or unlisted files")
    for name, digest in manifest.items():
        require(sha(contained(snapshot, name)) == digest, "source snapshot changed: " + name)
        require(sha(contained(ROOT, name)) == digest, "source changed since execution: " + name)
    for name, digest in PRESERVED.items():
        require(manifest.get(name) == digest, "preserved source missing or changed: " + name)
    for name in ("audit.py", "grammar.py", "reduce.py", "replay.py"):
        require("experiments/witness_reduction/" + name in manifest, "missing executable source: " + name)
    runtime = read(directory / "runtime.json")
    require(runtime["Os"] == "linux" and runtime["Architecture"] == "arm64" and
            re.fullmatch(r"sha256:[0-9a-f]{64}", runtime["Id"]), "runtime lacks immutable Linux ARM64 identity")
    require(plan["recipe"] == RECIPE and plan["half_period_ps"] == HALF and plan["phase_ps"] == PHASE,
            "recipe/cadence/phase changed")
    return plan, manifest, runtime


def validate_program(directory, variant):
    firmware = read(directory / "firmware.json")
    require(set(firmware) == {"mcp"}, "wrong firmware recipe set")
    program = firmware["mcp"]
    require(set(program) == {"engines", "bits_per_word", "program_sha256"} and
            program["bits_per_word"] == 16 and len(program["engines"]) == 1 and
            set(program["engines"][0]) == {"words"}, "program shape changed")
    words = program["engines"][0]["words"]
    count, digest = PROGRAMS[variant]
    require(len(words) == count and all(type(w) is int and 0 <= w < 65536 for w in words),
            "loaded firmware word count/range changed")
    bare = {k: v for k, v in program.items() if k != "program_sha256"}
    require(hashlib.sha256(json.dumps(bare, sort_keys=True).encode()).hexdigest() ==
            program["program_sha256"] == digest, "loaded firmware identity changed")
    require([int(v, 16) for v in (directory / "programs/mcp-0.hex").read_text().splitlines()] == words,
            "HEX differs from declared firmware")
    bench = (directory / "bench.v").read_text()
    require(not re.search(r"\bdut\s*\.", bench), "bench accesses internal DUT signals")
    require(re.findall(r'\$readmemh\("/work/programs/([^"/]+)",memory,0,(\d+)\);', bench) ==
            [("mcp-0.hex", str(count - 1))], "bench does not load the bound HEX")
    require(f"for(i=0;i<{count};i=i+1)begin host(1,memory[i][7:0]);host(2,memory[i][15:8]);end" in bench and
            "tt_um_stephen_ebert_protocol dut(.*);" in bench, "public loader binding changed")
    return dict(words=count, program_sha256=digest)


def csv_rows(path):
    with path.open() as source:
        rows = []
        for fields in csv.reader(source):
            require(len(fields) == len(ROW_FIELDS), "raw CSV field count changed")
            rows.append(dict(zip(ROW_FIELDS, map(int, fields))))
    return rows


def audit_case(directory, run, request, runtime):
    execution = read(directory / "execution.json")
    require(execution["status"] == "complete" and execution["evaluation_id"] == request["evaluation_id"] and
            execution["variant"] == request["variant"], "incomplete/misidentified execution")
    require(execution["image"] == runtime["Id"] and execution["network"] == "none" and
            execution["source_unchanged"] is True and execution["snapshot_unchanged"] is True and
            execution["plan_sha256"] == PLAN_SHA256 and
            execution["source_manifest_sha256"] == sha(run / "source-manifest.json"),
            "case source/runtime/plan binding changed")
    require(execution["returncodes"] == dict(materialize=0, compile=0, simulation=0, classify=0),
            "execution command did not succeed")
    nonnegative_number(execution["elapsed_s"], "execution elapsed time")
    require(execution["elapsed_s"] == request["elapsed_s"], "case elapsed time differs from request receipt")
    hashes = execution["artifact_sha256"]
    expected_artifacts = {"actions.json", "stimulus.json", "firmware.json", "programs/mcp-0.hex", "bench.v",
                          "commands.json", "materialize.log", "compile.log", "simulation.log", "classification.log",
                          "raw/witness.csv", "observations.json", "classification.json", "generation.json",
                          "simulation.vvp"}
    require(set(hashes) == expected_artifacts, "case artifact binding set differs")
    require({str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file()} ==
            expected_artifacts | {"execution.json"}, "case has missing or unlisted artifacts")
    for name, digest in hashes.items():
        require(sha(contained(directory, name)) == digest, "case artifact changed: " + name)
    actions = canonical_actions(read(directory / "actions.json"))
    require(actions == request["actions"], "request actions differ from executed case")
    program = validate_program(directory, request["variant"])
    compiler = "experiments/" + ("robust_trigger" if request["variant"] == "original" else "transaction_lifetime") + "/program.py"
    require(read(directory / "generation.json") == dict(size=size(actions), variant=request["variant"],
            compiler=compiler, **program), "generation receipt differs from bound actions/firmware")
    commands = read(directory / "commands.json")
    require(set(commands) == {"materialize", "compile", "simulation", "classify"}, "wrong command ledger")
    worker = ["-B", "-I", str(run / "source/experiments/witness_reduction/replay.py")]
    for stage in ("materialize", "classify"):
        expected = worker + ["--worker", stage, "--case", str(directory)]
        if stage == "materialize":
            expected += ["--variant", request["variant"]]
        require(commands[stage][1:] == expected, "worker did not use the exported isolated source: " + stage)
    expected_suffixes = {
        "compile": ["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o", "/work/simulation.vvp",
                    "/work/bench.v", "/source/src/project.v", "/source/src/programmable_output.v"],
        "simulation": ["/opt/oss-cad-suite/bin/vvp", "/work/simulation.vvp"],
    }
    for name, suffix in expected_suffixes.items():
        command = commands[name]
        require(command[command.index(runtime["Id"]) + 1:] == suffix, "unreviewed simulation input: " + name)
        require(command[command.index("--network") + 1] == "none" and "--read-only" in command and
                command[command.index("--host") + 1].startswith("unix:///"), "runtime not local/offline/read-only")
        require(f"type=bind,source={run / 'source'},target=/source,readonly" in command and
                f"type=bind,source={directory},target=/work" in command,
                "command source/work mounts differ from audited artifacts")
    log = (directory / "simulation.log").read_text()
    require("CASE_COMPLETE witness" in log and "MATRIX_COMPLETE" in log, "simulation completion absent")
    rows = csv_rows(directory / "raw/witness.csv")
    require(rows == read(directory / "observations.json"), "observations differ from raw simulator CSV")
    stimulus = read(directory / "stimulus.json")
    require(stimulus["spec"] == dict(id="witness", recipe="mcp", half_period_ps=HALF, phase_ps=PHASE),
            "stimulus metadata differs from frozen scope")
    observed_events = [[0, rows[0]["stimulus_drive"]]] + [[b["t_ps"] - 1, b["stimulus_drive"]]
        for a, b in zip(rows, rows[1:]) if a["stimulus_drive"] != b["stimulus_drive"]]
    require(stimulus["events"] == observed_events and stimulus["duration_ps"] == rows[-1]["t_ps"] - 2,
            "raw driven bus differs from the saved stimulus")
    bench = (directory / "bench.v").read_text()
    expected_delays, previous = [], 0
    for timestamp, value in stimulus["events"][1:]:
        expected_delays.append((str(timestamp - previous), str(value)))
        previous = timestamp
    require(re.findall(r"#(\d+) stimulus_drive=(\d+);", bench) == expected_delays and
            f"#{stimulus['duration_ps'] - previous};#2;last_row=~96'b0;sample;record=0;$fclose(fd);" in bench,
            "bench does not drive exactly the recorded stimulus")
    result = classify(rows, actions, RECIPE, HALF, PHASE)
    require(result == read(directory / "classification.json") == request["audit"] and
            result["classification"] == request["classification"], "saved classification differs from independent raw audit")
    return dict(actions=actions, rows=rows, audit=result, execution=execution, program=program,
                artifact_sha256=hashes, execution_sha256=sha(directory / "execution.json"))


def insert_boundary(rows, timestamp):
    require(rows[0]["t_ps"] < timestamp < rows[-1]["t_ps"], "control boundary outside trace")
    for i, row in enumerate(rows):
        if row["t_ps"] == timestamp:
            return
        if row["t_ps"] > timestamp:
            added = dict(rows[i - 1], t_ps=timestamp)
            rows.insert(i, added)
            return
    raise ValueError("control boundary missing")


def event_from(rows, boundary):
    """Change every raw alias coherently, preserving bus traffic and ownership."""
    rows = copy.deepcopy(rows)
    insert_boundary(rows, boundary)
    for row in rows:
        high = int(row["t_ps"] >= boundary)
        row["event"] = high
        row["output_value"] = row["output_value"] & ~4 | high << 2
        row["uio_out"] = row["uio_out"] & ~64 | high << 6
        row["uio_in"] = row["uio_in"] & ~64 | high << 6
    return rows


def corruption_controls(original, repaired, actions):
    frames = decode(original["rows"])
    signature = original["audit"]["fault_signature"]
    address = frames[signature["address_frame_index"]]
    wrong_boundary = address["pulses"][2]["fall_ps"] + 1
    wrong = classify(event_from(original["rows"], wrong_boundary), actions, RECIPE, HALF, PHASE)
    require(wrong["classification"] == "other_failure" and wrong["legal_i2c"],
            "coherent wrong-window event was not rejected as other_failure")
    payload = copy.deepcopy(original["rows"])
    data_frame = frames[1]
    pulse = data_frame["pulses"][9]
    begin, end = pulse["rise_ps"] - HALF + 1, pulse["fall_ps"] + 1
    insert_boundary(payload, begin)
    insert_boundary(payload, end)
    for row in payload:
        if begin <= row["t_ps"] < end:
            row["sda"] = 1
            row["stimulus_drive"] |= 1
            row["uio_in"] |= 16
    mismatch = classify(payload, actions, RECIPE, HALF, PHASE)
    require(mismatch["classification"] == "invalid" and
            mismatch["reason"] == "decoded transcript differs from grammar actions", "payload corruption was not invalid")
    stale = classify(event_from(repaired["rows"], signature["event_ps"]), actions, RECIPE, HALF, PHASE)
    require(stale["classification"] != "pass" and stale["legal_i2c"], "coherent repaired stale event passed")
    return {
        "coherent_wrong_event_window": dict(rejected=True, expected="other_failure", observed=wrong["classification"],
                                            event_ps=wrong_boundary, execution="in-memory copy only"),
        "altered_decoded_payload": dict(rejected=True, expected="invalid", observed=mismatch["classification"],
                                         reason=mismatch["reason"], execution="in-memory copy only"),
        "coherent_repaired_stale_event": dict(rejected=True, expected="non-pass", observed=stale["classification"],
                                              event_ps=signature["event_ps"], execution="in-memory copy only"),
    }


def apply_operation(actions, operation):
    """Interpret the logged shrink without importing or trusting reducer code."""
    actions = canonical_actions(actions)
    require(type(operation) is dict, "operation is not a dictionary")
    kind = operation.get("kind")
    if kind in ("delete_chunk", "keep_chunk"):
        require(set(operation) == {"kind", "start", "stop"}, "chunk operation fields changed")
        begin, end = operation["start"], operation["stop"]
        require(type(begin) is type(end) is int and 0 <= begin < end <= len(actions), "bad chunk boundary")
        return actions[:begin] + actions[end:] if kind == "delete_chunk" else actions[begin:end]
    require(set(operation) == {"kind", "index"} and type(operation["index"]) is int,
            "single operation fields changed")
    for candidate_operation, candidate in neighbors(actions):
        if operation == candidate_operation:
            return candidate
    raise ValueError("accepted operation is outside the frozen grammar")


def audit_run(directory):
    directory = Path(directory).resolve()
    plan, manifest, runtime = provenance(directory)
    result, execution = read(directory / "result.json"), read(directory / "execution.json")
    require(result["schema"] == "witness-reduction-result-v1" and
            result["algorithm"] in ("ordinary", "event_priority") and result["plan_sha256"] == PLAN_SHA256 and
            result["seed"] == plan["seed"] and result["source_unchanged"] is True, "run/result identity changed")
    require(execution["schema"] == "witness-reduction-execution-v1" and execution["status"] == "complete" and
            execution["plan_sha256"] == PLAN_SHA256 and execution["image"] == runtime["Id"] and
            execution["network"] == "none" and execution["source_unchanged"] is True and
            execution["snapshot_unchanged"] is True and execution["docker_host"].startswith("unix:///"),
            "run execution is incomplete or unbound")
    require(execution["source_manifest_sha256"] == sha(directory / "source-manifest.json") and
            execution["requests_sha256"] == sha(directory / "requests.jsonl"), "run manifest/ledger digest changed")
    requests = [json.loads(line) for line in (directory / "requests.jsonl").read_text().splitlines()]
    require(requests and all(type(request) is dict for request in requests), "empty or malformed request ledger")
    seen, cases, by_id = {}, {}, {}
    purpose_ids = {purpose: [] for purpose in ("search", "certification", "repair")}
    costs = {purpose + suffix: 0 for purpose in purpose_ids for suffix in ("_replays", "_cache_hits")}
    for number, request in enumerate(requests, 1):
        call_id = request["call_id"]
        require(call_id == f"req{number:06d}", "request ledger is not complete and chronological")
        require(request["variant"] in PROGRAMS and request["purpose"] in purpose_ids and
                type(request["cache_hit"]) is bool, "unknown request variant/purpose/cache state")
        require((request["variant"] == "repaired") == (request["purpose"] == "repair"),
                "repaired and original cost categories mixed")
        actions = canonical_actions(request["actions"])
        require(request["size"] == size(actions), "request size differs from decoded grammar")
        nonnegative_number(request["elapsed_s"], "request elapsed time")
        purpose_ids[request["purpose"]].append(call_id)
        costs[request["purpose"] + ("_cache_hits" if request["cache_hit"] else "_replays")] += 1
        cache_key = (request["variant"], key(actions))
        if request["cache_hit"]:
            require(cache_key in seen, "cache hit has no earlier request in this run")
            prior = seen[cache_key]
            for field in ("evaluation_id", "case_path", "classification", "audit", "size", "actions", "variant"):
                require(request[field] == prior[field], "cache hit changed cached evidence: " + field)
        else:
            require(cache_key not in seen, "duplicate uncached replay defeats declared per-run cache")
            evaluation_id = f"case{len(cases) + 1:06d}"
            require(request["evaluation_id"] == evaluation_id and request["case_path"] == "cases/" + evaluation_id,
                    "case numbering/path changed or refers to another run")
            case_dir = contained(directory, request["case_path"])
            cases[evaluation_id] = audit_case(case_dir, directory, request, runtime)
            seen[cache_key] = request
        by_id[call_id] = request
    require({p.name for p in (directory / "cases").iterdir()} == set(cases), "missing or unlogged case artifacts")
    require(execution["cases"] == {eid: case["execution_sha256"] for eid, case in cases.items()},
            "case receipts differ from run execution ledger")
    totals = dict(total_replays=len(cases), total_requests=len(requests),
                  total_cache_hits=sum(r["cache_hit"] for r in requests))
    require(execution["request_count"] == totals["total_requests"] and
            execution["execution_count"] == totals["total_replays"] and
            execution["cache_hits"] == totals["total_cache_hits"], "execution costs differ from full request ledger")
    require(len(cases) <= plan["budget"]["maximum_uncached_replays_per_algorithm"], "frozen replay budget exceeded")
    require(result["request_ids_by_purpose"] == purpose_ids, "result omitted/reclassified requests")
    summary = result["summary"]
    for name, count in {**costs, **totals}.items():
        require(type(summary[name]) is int and summary[name] == count, "reported cost differs: " + name)
    for purpose in purpose_ids:
        name = purpose + "_seconds"
        seconds = sum(request["elapsed_s"] for request in requests if request["purpose"] == purpose)
        nonnegative_number(summary[name], name)
        require(summary[name] == seconds, "reported phase time differs from request ledger: " + name)
        costs[name] = seconds
    nonnegative_number(summary["wall_seconds"], "wall time")
    nonnegative_number(execution["elapsed_s"], "execution wall time")
    uncached_seconds = sum(case["execution"]["elapsed_s"] for case in cases.values())
    require(summary["wall_seconds"] >= uncached_seconds and execution["elapsed_s"] >= uncached_seconds,
            "reported wall time is shorter than its sequential uncached replays")
    require(summary["initial_size"] == size(plan["seed"]) and
            summary["final_size"] == size(result["final_actions"]), "reported endpoint size changed")
    initial = by_id[result["initial_request_id"]]
    require(initial == requests[0] and initial["purpose"] == "search" and initial["variant"] == "original" and
            initial["actions"] == plan["seed"] and initial["classification"] == "same_fault", "initial seed did not fail as declared")
    current, previous_request = canonical_actions(plan["seed"]), 0
    accepted = []
    for step in result["accepted_steps"]:
        request = by_id[step["request_id"]]
        require(step["before"] == current, "accepted shrink path is discontinuous")
        candidate = apply_operation(current, step["operation"])
        require(step["after"] == candidate == request["actions"] and size_tuple(candidate) < size_tuple(current),
                "accepted step differs from declared operation or fails to shrink")
        require(request["classification"] == "same_fault" and request["variant"] == "original" and
                request["purpose"] == "search", "accepted shrink did not preserve original fault")
        request_number = int(request["call_id"][3:])
        require(request_number > previous_request, "accepted steps are not chronological")
        previous_request = request_number
        current = candidate
        accepted.append(dict(operation=step["operation"], request_id=step["request_id"], size=size(candidate)))
    final_actions = canonical_actions(result["final_actions"])
    require(current == final_actions, "final actions differ from accepted path")
    final_request = by_id[result["final_original_request_id"]]
    require(final_request["actions"] == final_actions and final_request["variant"] == "original" and
            final_request["purpose"] == "certification" and final_request["classification"] == "same_fault",
            "final original witness does not reproduce the frozen fault")
    repair_request = by_id[result["repair_request_id"]]
    require(repair_request["actions"] == final_actions and repair_request["variant"] == "repaired" and
            repair_request["purpose"] == "repair" and repair_request["classification"] == "pass",
            "final witness fails the existing repair")
    expected, used = [], set()
    for operation, actions in neighbors(final_actions):
        if key(actions) not in used:
            expected.append((operation, actions))
            used.add(key(actions))
    certification = result["certification"]
    require(len(certification) == len(expected), "single-operation certification is incomplete")
    certificates = []
    for record, (operation, actions) in zip(certification, expected):
        require(record["operation"] == operation and record["actions"] == actions,
                "certified neighbors differ from independently enumerated frozen operations")
        request = by_id[record["request_id"]]
        require(request["purpose"] == "certification" and request["variant"] == "original" and
                request["actions"] == actions and request["classification"] in ("pass", "other_failure"),
                "a smaller neighbor retains the fault or lacks valid wire evidence")
        certificates.append(dict(operation=operation, size=size(actions), request_id=record["request_id"],
                                 classification=request["classification"]))
    require(set(purpose_ids["certification"]) == {result["final_original_request_id"]} |
            {record["request_id"] for record in certification}, "unaccounted certification request")
    require(purpose_ids["repair"] == [result["repair_request_id"]], "repair replay categories changed")
    quiet = []
    for index, action in enumerate(final_actions):
        matches = [by_id[record["request_id"]] for record in certification if record["actions"] == [action]]
        require(matches, "each-final-action-alone control is missing from minimality evidence")
        require(all(r["classification"] == "pass" and r["audit"]["event_rises_ps"] == [] and
                    r["audit"]["final_event"] == 0 for r in matches), "final action alone is not quiet")
        quiet.append(dict(action_index=index, request_id=matches[0]["call_id"], classification="pass", event_count=0))
    original, repaired = cases[final_request["evaluation_id"]], cases[repair_request["evaluation_id"]]
    controls = corruption_controls(original, repaired, final_actions)
    controls["each_final_action_alone"] = dict(passed=True, cases=quiet, execution="existing certification evidence")
    return dict(schema="witness-reduction-audit-v1", status="accepted", directory=str(directory),
                algorithm=result["algorithm"], plan_sha256=PLAN_SHA256, seed=plan["seed"], final_actions=final_actions,
                initial_size=size(plan["seed"]), final_size=size(final_actions),
                accepted_steps=accepted, certification=certificates, one_minimal=True,
                final_original=original["audit"], final_repaired=repaired["audit"],
                program_identities={variant: dict(words=count, program_sha256=digest)
                                    for variant, (count, digest) in PROGRAMS.items()},
                costs={**costs, **totals, "wall_seconds": summary["wall_seconds"],
                       "uncached_execution_seconds": sum(case["execution"]["elapsed_s"] for case in cases.values())},
                classifications={call_id: request["classification"] for call_id, request in by_id.items()},
                corruption_controls=controls, source_unchanged=True,
                source_manifest_sha256=sha(directory / "source-manifest.json"),
                result_sha256=sha(directory / "result.json"), requests_sha256=sha(directory / "requests.jsonl"),
                execution_sha256=sha(directory / "execution.json"),
                limitations=plan["limits"], seed_origin=plan["seed_origin"],
                comparison_limit="One known development seed; no new reduction method, unseen-fault, automatic-discovery, or overall superiority claim.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    require(not output.exists(), "refusing to replace existing independent audit evidence")
    report = audit_run(args.run)
    output.parent.mkdir(parents=True, exist_ok=True)
    snapshot = output.parent / ("auditor-" + sha(__file__) + ".py")
    if not snapshot.exists():
        snapshot.write_bytes(Path(__file__).read_bytes())
    require(sha(snapshot) == sha(__file__), "auditor snapshot changed")
    report.update(auditor_sha256=sha(__file__), auditor_source_path=str(snapshot))
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(status=report["status"], algorithm=report["algorithm"], final_size=report["final_size"],
                          costs=report["costs"])))


if __name__ == "__main__":
    main()
