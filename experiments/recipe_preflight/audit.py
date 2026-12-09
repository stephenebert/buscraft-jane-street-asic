#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independently qualify a requested recipe from actual raw public-port CSV.

No compiler, traffic generator or simulation launcher is imported. The caller
supplies the intended recipe separately from the candidate's own metadata.
Framing, cadence, byte selection, event timing and the full case matrix are
reconstructed here; simulator completion is not functional acceptance.
"""
import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from experiments.robust_trigger.audit import decode, check_frame_identity

PREFIXES = ("none", "other_address", "other_register", "address_nack",
            "pointer_nack", "partial_stop", "restart_other_address")
CONDITIONS = ("short_idle", "short_unrelated_stop", "short_target_stop",
              "short_unrelated_restart", "short_target_restart", "full_target")
HALF_PERIODS, PHASES = (5_000_000, 1_300_000), (0, 25_000, 37_500)
ROW_FIELDS = ("t_ps", "sda", "scl", "event", "irq_n", "stimulus_drive", "output_mask",
              "output_value", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe",
              "rst_n", "ena", "host")
SOURCE_PATHS = (
    "experiments/recipe_preflight/plan.json", "experiments/recipe_preflight/runner.py",
    "experiments/recipe_preflight/stimulus.py", "experiments/recipe_preflight/audit.py",
    "experiments/transaction_lifetime/program.py", "experiments/robust_trigger/program.py",
    "experiments/robust_trigger/run.py", "experiments/robust_trigger/stimulus.py",
    "experiments/robust_trigger/audit.py", "tools/protocol_program.py",
    "tools/hardware_profile.py", "experiments/recipe_preflight/flex_bench.py",
    "experiments/recipe_preflight/routing_bench.py", "src/flex_top.v", "src/flex_loader.v", "src/flex_core.v",
    "experiments/flexibility/rtl/flex_top.v", "experiments/flexibility/rtl/flex_loader.v",
    "experiments/flexibility/rtl/flex_core.v",
    "src/project.v", "src/programmable_output.v", "LICENSE",
)
PINNED = {
    "experiments/flexibility/rtl/flex_top.v": "790f28557f54be22a43e61c9b57b1cc773017ed632da00a90fe52e995a6b9495",
    "experiments/flexibility/rtl/flex_loader.v": "4556dc4d8e4946fca0c967f9bc4947cf2b5b91e08541cda28c7eb6ae585b659c",
    "experiments/flexibility/rtl/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "experiments/recipe_preflight/plan.json": "ffdd0ad525cb92e315ad923e957b7a65d7ee5a30659a18874289b337d47bd9a9",
    "src/project.v": "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
    "experiments/transaction_lifetime/program.py": "44afae9333b29252052ca53b70657fc6bf75f0590a18265cf82bba3f61d39bee",
    "experiments/robust_trigger/audit.py": "76af838959280c82987e9ab11c2e5608d315600a65f241bc0c7e15ddfd103cba",
    "experiments/robust_trigger/run.py": "6b4d3f4565414b918eb0befa73ad5c94f1902a92a9b88a7d5973cad930f09df8",
    "experiments/robust_trigger/stimulus.py": "f53093fad50e1153443ea53c2038fd9b4a1cf156b2b43ecd9c60e29abd7f4f8a",
    "tools/protocol_program.py": "c464e838dddcd0b67448f6b59bd59886baa15974688a1670d935a101a5cedf51",
}
# Immutable public-only wrapper, clock and loader task before per-case bodies.
# This is a provenance check, never an expected DUT output/waveform digest.
BENCH_PREFIX_SHA256 = "231c75dc43013bbef8de0f798811fca09f2c255ab3fc93b35cdb22f511faa204"

FLEX_BENCH_PREFIX_SHA256 = ['83a1e6c969fde351d64d75240c60d0631203d8fc7b6e6769ec32071289ccac39', 'fa93442d462e42d14b5973f7ccfc5b7dc8ed94c1e009699f85ca0d1fd43985a2']


ROUTING_BENCH_PREFIX_SHA256 = ['70e3696965c63942fa077de52bc5b599160e23d970d6338bf1dc2d68cd8b0d8c', '4e8a09bb43e35b997ca496ffd4cdc51088047dbe156456b14611c335fce82862']

def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def regular(directory, relative):
    name = Path(relative)
    require(not name.is_absolute() and ".." not in name.parts, "unsafe evidence path")
    path = directory / name
    require(path.is_file() and not path.is_symlink() and
            path.resolve().is_relative_to(directory.resolve()), "missing or escaping evidence: " + relative)
    return path


def normalize_expected(value):
    """Independent external-contract validation; booleans are not integers."""
    require(type(value) is dict, "expected recipe must be an object")
    fields = {"address": (8, 119), "pointer": (0, 255),
              "data_byte": (0, 1), "fall_in_byte": (1, 8)}
    if set(value) == set(fields):
        value = dict(value, id="user", output_pin=2, output_level=1)
    require(set(value) == set(fields) | {"id", "output_pin", "output_level"},
            "unexpected recipe fields")
    for name, (low, high) in fields.items():
        require(type(value[name]) is int and low <= value[name] <= high,
                "invalid expected recipe field: " + name)
    require(value["id"] == "user" and type(value["output_pin"]) is int and value["output_pin"] == 2
            and type(value["output_level"]) is int and value["output_level"] == 1,
            "recipe must select fixed rising P2 event")
    return value


def expected_specs():
    result = []
    for prefix, present, half, phase in itertools.product(PREFIXES, (False, True), HALF_PERIODS, PHASES):
        result.append(dict(id=f"robust-{prefix}-target{int(present)}-h{half}-p{phase}",
            family="robust", prefix=prefix, target_present=present, recipe="user",
            half_period_ps=half, phase_ps=phase))
    for condition, half, phase in itertools.product(CONDITIONS, HALF_PERIODS, PHASES):
        result.append(dict(id=f"lifetime-{condition}-h{half}-p{phase}", family="lifetime",
            condition=condition, recipe="user", half_period_ps=half, phase_ps=phase))
    return result


def lifetime_identity(frames, recipe, condition):
    """Declared one-byte termination followed by zero/one complete transfer."""
    address, pointer = recipe["address"], recipe["pointer"]

    def transfer(addr, size, ending="stop"):
        return [dict(bytes=[addr << 1, pointer], acks=[0, 0], terminated_by="restart"),
                dict(bytes=[addr << 1 | 1] + [0] * size,
                     acks=[0] * size + [1], terminated_by=ending)]

    if condition == "full_target":
        wanted = transfer(address, 2)
    else:
        ending = "restart" if condition.endswith("restart") else "stop"
        wanted = transfer(address, 1, ending)
        if condition != "short_idle":
            wanted += transfer(address ^ 2 if "unrelated" in condition else address, 2)
    signatures = [{key: f[key] for key in ("bytes", "acks", "terminated_by")} for f in frames]
    require(signatures == wanted, "lifetime address, pointer, ACK, length or termination differs")


def route_contract(hardware_profile, engine, pin_mapping=None, writable_mask=None):
    require(hardware_profile in ("legacy-v1", "flex-v2", "flex-v3") and type(engine) is int and
            0 <= engine < (1 if hardware_profile == "legacy-v1" else 2), "invalid requested hardware profile/engine")
    if hardware_profile != "flex-v3":
        require(pin_mapping is None and writable_mask is None, "routing is only supported by flex-v3")
        return {}
    mapping = list(range(4*engine, 4*engine+4)) if pin_mapping is None else pin_mapping
    mask = 15 if writable_mask is None else writable_mask
    require(type(mapping) in (list, tuple) and len(mapping) == 4 and
            all(type(p) is int and 0 <= p < 8 for p in mapping) and len(set(mapping)) == 4,
            "recipe requires four distinct physical pins")
    require(type(mask) is int and 0 <= mask < 16 and mask & 4, "recipe requires writable event P2")
    return dict(pin_mapping=list(mapping), writable_mask=mask)


def public_rows(rows, hardware_profile="legacy-v1", engine=0, pin_mapping=None, writable_mask=None):
    route = route_contract(hardware_profile, engine, pin_mapping, writable_mask)
    flex = hardware_profile != "legacy-v1"
    shift = engine * 4 if flex else 4
    mapping = route.get("pin_mapping", list(range(shift, shift+4)))
    def physical(value):
        return sum(((value >> i) & 1) << pin for i, pin in enumerate(mapping))
    def logical(value):
        return sum(((value >> pin) & 1) << i for i, pin in enumerate(mapping))
    require(rows and rows[0]["t_ps"] == 0, "trace does not begin at arming")
    require(all(type(r["t_ps"]) is int and r["t_ps"] >= 0 for r in rows), "invalid timestamp")
    require(all(a["t_ps"] < b["t_ps"] for a, b in zip(rows, rows[1:])), "timestamps not increasing")
    require(rows[0]["sda"] == rows[0]["scl"] == rows[0]["irq_n"] == 1,
            "bus is not initially idle")
    host = rows[0]["host"], rows[0]["ui_in"]
    failures = set()
    if rows[0]["event"] != 0:
        failures.add("event_already_high_at_arming")
    for row in rows:
        require(set(row) == set(ROW_FIELDS), "raw field inventory differs")
        require(all(type(row[k]) is int and row[k] in (0, 1) for k in
                    ("sda", "scl", "event", "irq_n", "rst_n", "ena")), "nonbinary public pin")
        require(all(type(row[k]) is int and 0 <= row[k] <= 255 for k in
                    ("ui_in", "uio_in", "uo_out", "uio_out", "uio_oe")), "invalid public port")
        require(type(row["host"]) is int and 0 <= row["host"] <= 7, "invalid host bits")
        require(row["rst_n"] == row["ena"] == 1 and (row["host"], row["ui_in"]) == host,
                "host/reset/enable changed after arming")
        require(type(row["output_mask"]) is int and 0 <= row["output_mask"] <= 15 and
                type(row["output_value"]) is int and 0 <= row["output_value"] <= 15,
                "invalid normalized output")
        require(row["stimulus_drive"] in (8, 9, 10, 11), "invalid external input driver")
        require(row["output_mask"] == logical(row["uio_oe"]) and
                row["output_value"] == logical(row["uio_out"]), "raw output port binding differs")
        resolved = ((row["stimulus_drive"] & ~(row["output_mask"] & ~row["output_value"]) & 11)
                    | (row["output_mask"] & row["output_value"] & 4))
        require(resolved == row["sda"] | row["scl"] << 1 | row["event"] << 2 | row["irq_n"] << 3,
                "resolved wire aliases do not match raw outputs")
        require(row["uio_in"] == (physical(resolved) if flex else ((resolved << 4) | row["host"])),
                "raw input port binding differs")
        if flex:
            require(row["host"] == 0 and ((row["ui_in"] >> 3) & 1) == engine,
                    "candidate engine selection/host binding differs")
        if row["output_mask"] != 4 or row["uio_oe"] != (physical(4) if flex else 0x48):
            failures.add("undeclared_pin_ownership")
        if row["uo_out"] & (0xE0 if flex else 0xF0) != (0x20 if flex else 0x10):
            failures.add("engine_not_running_or_faulted")
        if row["sda"] != row["stimulus_drive"] & 1 or row["scl"] != (row["stimulus_drive"] >> 1) & 1:
            failures.add("protocol_bus_interference")
        if row["irq_n"] != 1:
            failures.add("irq_interference")
    return failures


def cadence(rows, frames, spec):
    half, phase = spec["half_period_ps"], spec["phase_ps"]
    if not frames:
        require(spec["family"] == "robust" and spec["prefix"] == "none" and not spec["target_present"],
                "missing required wire traffic")
        require(rows[-1]["t_ps"] == 20_000_000 + phase + 10 * half + 2,
                "idle observation duration changed")
        return
    extra = 4 * half if spec["family"] == "robust" and spec["prefix"] == "none" else 0
    require(frames[0]["begin_ps"] == 20_000_000 + phase + extra + 1,
            "initial START phase/delay changed")
    for index, frame in enumerate(frames):
        pulses = frame["pulses"]
        require(pulses[0]["rise_ps"] - frame["begin_ps"] == 2 * half, "START hold cadence changed")
        for j, pulse in enumerate(pulses):
            require(pulse["fall_ps"] - pulse["rise_ps"] == half, "SCL HIGH cadence changed")
            if j:
                require(pulse["rise_ps"] - pulses[j - 1]["fall_ps"] == half, "SCL LOW cadence changed")
        require(frame["end_ps"] - pulses[-1]["fall_ps"] == 2 * half, "framing setup cadence changed")
        if index:
            prior = frames[index - 1]
            require(frame["begin_ps"] - prior["end_ps"] ==
                    (0 if prior["terminated_by"] == "restart" else 5 * half), "inter-frame idle changed")
    require(rows[-1]["t_ps"] - frames[-1]["end_ps"] == 11 * half + 1, "final observation too short/changed")
    require(rows[-1]["sda"] == rows[-1]["scl"] == 1, "bus did not finish idle")


def first_window(frames, recipe):
    """Select the first complete matching write-pointer/restart/read on wires.

    Byte zero in an initial one-byte read is valid. Byte one requires the
    preceding data byte's controller ACK and may occur only in a later read.
    This rule is independent of case labels and generator target annotations.
    """
    for index, read_frame in enumerate(frames[1:], 1):
        write = frames[index - 1]
        if (write["bytes"] != [recipe["address"] << 1, recipe["pointer"]]
                or write["acks"] != [0, 0] or write["terminated_by"] != "restart"
                or write["end_ps"] != read_frame["begin_ps"]
                or read_frame["bytes"][0] != recipe["address"] << 1 | 1):
            continue
        selected = recipe["data_byte"]
        if len(read_frame["bytes"]) < selected + 2 or read_frame["acks"][:selected + 1] != [0] * (selected + 1):
            continue
        pulse = 9 + selected * 9 + recipe["fall_in_byte"] - 1
        return [read_frame["pulses"][pulse]["fall_ps"], read_frame["pulses"][pulse + 1]["rise_ps"]]
    return None


def audit_case(case, recipe, hardware_profile="legacy-v1", engine=0, **routing):
    rows, spec = case["rows"], case["spec"]
    failures = public_rows(rows, hardware_profile, engine, **routing)
    frames = decode(rows)
    if spec["family"] == "robust":
        check_frame_identity(frames, recipe, spec["prefix"], spec["target_present"])
    else:
        lifetime_identity(frames, recipe, spec["condition"])
    cadence(rows, frames, spec)
    window = first_window(frames, recipe)
    rises = [b["t_ps"] for a, b in zip(rows, rows[1:]) if a["event"] == 0 and b["event"] == 1]
    falls = [b["t_ps"] for a, b in zip(rows, rows[1:]) if a["event"] == 1 and b["event"] == 0]
    if len(rises) != int(window is not None):
        failures.add("wrong_event_count")
    if falls:
        failures.add("event_did_not_remain_asserted")
    if rows[-1]["event"] != int(window is not None):
        failures.add("wrong_final_event_level")
    if window is not None and len(rises) == 1 and not window[0] < rises[0] < window[1]:
        failures.add("event_outside_first_requested_window")
    return dict(id=case["id"], status="qualified" if not failures else "rejected", evidence_valid=True,
        requirement_failures=sorted(failures), expected_window_ps=window, event_rises_ps=rises,
        event_falls_ps=falls, latency_ps=rises[0] - window[0] if window is not None and len(rises) == 1 else None,
        decoded_frames=[{k: f[k] for k in ("bytes", "acks", "terminated_by")} for f in frames],
        public_rows=len(rows), wire_phase_residues_ps=sorted({p["rise_ps"] % 50_000 for f in frames for p in f["pulses"]}))


def provenance(directory, recipe, hardware_profile="legacy-v1", engine=0, **routing):
    flex = hardware_profile != "legacy-v1"
    require(read(regular(directory, "hardware.json")) == dict(hardware_profile=hardware_profile, engine=engine, **routing),
            "hardware profile/engine differs from external request")
    require(read(regular(directory, "recipe.json")) == recipe, "candidate recipe differs from external request")
    manifest = read(regular(directory, "source-manifest.json"))
    require(set(manifest) == set(SOURCE_PATHS), "incomplete or unexpected source snapshot")
    for name, digest in manifest.items():
        require(sha(regular(directory, "source/" + name)) == digest == sha(ROOT / name),
                "source snapshot/current source differs: " + name)
        if name in PINNED:
            require(digest == PINNED[name], "preserved production/tool source changed: " + name)
    firmware = read(regular(directory, "firmware.json"))
    require(firmware["schema"] == "recipe-preflight-firmware-v1" and firmware["bits_per_word"] == 16,
            "unknown firmware record")
    words = firmware["words"]
    require(type(words) is list and 1 <= len(words) <= (128 if flex else 64) and
            all(type(w) is int and 0 <= w <= 65535 for w in words), "invalid instruction words")
    program_digest = hashlib.sha256(json.dumps(dict(engines=[dict(words=words)], bits_per_word=16), sort_keys=True).encode()).hexdigest()
    require(firmware["program_sha256"] == program_digest, "program digest mismatch")
    encoded = "".join(f"{w:04x}\n" for w in words).encode()
    require(regular(directory, "candidate.hex").read_bytes() == encoded ==
            regular(directory, "programs/user-0.hex").read_bytes(), "public loader HEX differs from candidate")
    require(firmware["candidate_sha256"] == sha(directory / "candidate.hex") and
            firmware["recipe_sha256"] == sha(directory / "recipe.json"), "candidate/recipe digest mismatch")
    require(firmware["source"] in ("external_hex", "repaired_compiler"), "unknown candidate origin")
    if firmware["source"] == "external_hex":
        supplied = regular(directory, "candidate-input.hex").read_text(encoding="ascii").splitlines()
        require(all(re.fullmatch(r"[0-9a-fA-F]{4}", line) for line in supplied) and
                [int(line, 16) for line in supplied] == words, "supplied HEX differs from simulated candidate")
    else:
        command = read(regular(directory, "compiler-command.json"))
        code = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
                "from experiments.transaction_lifetime.program import firmware;"
                "print(json.dumps(firmware(json.loads(sys.argv[2])).words))")
        require(len(command) == 7 and command[1:5] == ["-B", "-I", "-c", code] and
                Path(command[5]).name == "source" and json.loads(command[6]) == recipe,
                "compiler recipe/source invocation differs")
        require(json.loads(regular(directory, "compiler.log").read_text()) == words, "compiler output differs from loaded words")
    execution = read(regular(directory, "execution.json"))
    require(execution["status"] == "simulation_complete" and execution["source_unchanged"] is True
            and execution["cases"] == 120 and execution["program_sha256"] == program_digest
            and execution["candidate_sha256"] == firmware["candidate_sha256"]
            and execution["recipe_sha256"] == firmware["recipe_sha256"], "incomplete/unbound execution")
    commands = read(regular(directory, "commands.json"))
    require(type(commands) is list and len(commands) == 2 and len(commands[0]) == (10 if flex else 9),
            "unexpected command structure")
    work = str(Path(commands[0][5]).parent)
    expected_commands = [["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
        work + "/simulation.vvp", work + "/bench.v",
        *([work + "/source/src/" + f for f in ("flex_top.v", "flex_loader.v", "flex_core.v")] if routing else
          [work + "/source/experiments/flexibility/rtl/" + f for f in
            ("flex_top.v", "flex_loader.v", "flex_core.v")] if flex else
          [work + "/source/src/project.v", work + "/source/src/programmable_output.v"])],
        ["/opt/oss-cad-suite/bin/vvp", work + "/simulation.vvp"]]
    require(commands == execution["commands"] == expected_commands, "compiled source/command differs")
    if firmware["source"] == "repaired_compiler":
        require(command[5] == work + "/source", "compiler did not use simulated source snapshot")
    bound = ("hardware.json", "bench.v", "stimuli.json", "observations.json", "firmware.json", "source-manifest.json",
             "commands.json", "compile.log", "simulation.log")
    require(set(execution["artifact_sha256"]) == set(bound), "execution artifact inventory differs")
    for name in bound:
        require(execution["artifact_sha256"][name] == sha(regular(directory, name)), "execution artifact digest differs: " + name)
    bench = (directory / "bench.v").read_text()
    boundary = "record=0;rst_n=0;ui_in=0;host_bits=0;request_bit=0;stimulus_drive=11;"
    prefix = bench.split(boundary, 1)[0]
    require(hashlib.sha256(prefix.encode()).hexdigest() == (ROUTING_BENCH_PREFIX_SHA256[engine] if routing else FLEX_BENCH_PREFIX_SHA256[engine] if flex else BENCH_PREFIX_SHA256),
            "public wrapper/clock/loader task differs")
    if routing:
        setup = 'route0=%d;route1=%d;route2=%d;route3=%d;route_mask=%d;configure_routes;' % (*routing["pin_mapping"], routing["writable_mask"])
        require(bench.count(setup) == 120 and bench.count("configure_routes;") == 121,
                "route descriptor/commit count differs")
    require(not re.search(r"\bdut\.", bench), "bench accesses internal DUT state")
    loads = re.findall(r'\$readmemh\("([^"\n]+)",memory,0,(\d+)\);', bench)
    require(loads == [(work + "/programs/user-0.hex", str(len(words) - 1))] * 120,
            "bench does not load the candidate for every case")
    loop = f"for(i=0;i<{len(words)};i=i+1)begin host(1,memory[i][7:0]);host(2,memory[i][15:8]);end"
    require(bench.count(loop) == 120 and bench.count("host(3,1);") == 120,
            "public loader/arming count differs")
    return firmware, execution, manifest, work


def audit(output, expected_recipe, hardware_profile="legacy-v1", engine=0, pin_mapping=None, writable_mask=None):
    """Return qualified/rejected; malformed or missing evidence raises."""
    routing = route_contract(hardware_profile, engine, pin_mapping, writable_mask)
    directory = Path(output).resolve()
    recipe = normalize_expected(expected_recipe)
    firmware, execution, manifest, work = provenance(directory, recipe, hardware_profile, engine, **routing)
    observations = read(directory / "observations.json")
    require(observations["implementation"] == "ours", "wrong observed implementation")
    cases, wanted = observations["cases"], expected_specs()
    require(len(cases) == 120 and [c["spec"] for c in cases] == wanted and
            [c["id"] for c in cases] == [s["id"] for s in wanted], "missing, duplicated or undeclared case")
    # Metadata equality alone does not prove exercised traffic: audit_case below
    # independently decodes the actual raw wire sequence for every declared case.
    require(all(type(c["spec"].get("target_present", False)) is bool for c in cases), "nonboolean target flag")
    stimuli = read(directory / "stimuli.json")
    require([item["spec"] for item in stimuli] == wanted, "stimulus/observation case binding differs")
    log = (directory / "simulation.log").read_text()
    require(log.splitlines().count("MATRIX_COMPLETE") == 1 and
            [line.removeprefix("CASE_COMPLETE ") for line in log.splitlines() if line.startswith("CASE_COMPLETE ")]
            == [s["id"] for s in wanted], "simulation completion markers differ")
    require(set(execution["raw_sha256"]) == {c["id"] + ".csv" for c in cases}, "raw execution inventory differs")
    require({p.name for p in (directory / "raw").iterdir()} == set(execution["raw_sha256"]), "raw file inventory differs")
    results, raw_hashes = [], {}
    for case in cases:
        require(case["program_sha256"] == firmware["program_sha256"], "case program binding differs")
        leaf = case["id"] + ".csv"
        path = regular(directory, "raw/" + leaf)
        rows = []
        with path.open() as stream:
            for values in csv.reader(stream):
                require(len(values) == len(ROW_FIELDS), "raw CSV column count differs")
                rows.append(dict(zip(ROW_FIELDS, map(int, values))))
        require(rows == case["rows"], "summarized rows differ from raw simulator CSV")
        raw_hashes[leaf] = sha(path)
        require(raw_hashes[leaf] == execution["raw_sha256"][leaf], "raw execution digest differs")
        results.append(audit_case(case, recipe, hardware_profile, engine, **routing))
    passed = sum(result["status"] == "qualified" for result in results)
    latencies = [r["latency_ps"] for r in results if r["status"] == "qualified" and r["latency_ps"] is not None]
    artifacts = {name: sha(regular(directory, name)) for name in
        ("hardware.json", "recipe.json", "firmware.json", "candidate.hex", "programs/user-0.hex", "source-manifest.json",
         "commands.json", "execution.json", "bench.v", "stimuli.json", "observations.json", "compile.log", "simulation.log")}
    return dict(hardware_profile=hardware_profile, engine=engine, **routing, schema="recipe-preflight-independent-audit-v1", status="qualified" if passed == 120 else "rejected",
        expected_recipe=recipe, cases_total=120, passed_cases=passed, failed_cases=120 - passed,
        families={family: dict(total=sum(c["spec"]["family"] == family for c in cases),
            passed=sum(c["spec"]["family"] == family and r["status"] == "qualified" for c, r in zip(cases, results)))
            for family in ("robust", "lifetime")}, program_words=len(firmware["words"]),
        candidate_sha256=firmware["candidate_sha256"], recipe_sha256=firmware["recipe_sha256"],
        program_sha256=firmware["program_sha256"], latency_ps_range=[min(latencies), max(latencies)] if latencies else None,
        artifact_sha256=artifacts, raw_csv_sha256=raw_hashes, source_sha256=manifest, cases=results,
        auditor_sha256=sha(__file__), execution_path=work,
        limits=["120 specified ideal digital histories; passing does not establish arbitrary-bus correctness.",
                "Independent public-port decoding, not native-driver, analog or silicon execution.",
                "Artifact consistency and recorded execution provenance, not cryptographic authenticity.",
                "No human productivity, competitive superiority, novel algorithm or selection-probability claim."])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--expected-recipe", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--hardware-profile", choices=("legacy-v1", "flex-v2", "flex-v3"), default="legacy-v1")
    parser.add_argument("--engine", type=int, default=0)
    parser.add_argument("--pin-mapping", type=lambda s: tuple(map(int, s.split(","))))
    parser.add_argument("--writable-mask", type=lambda s: int(s, 0))
    args = parser.parse_args()
    require(not args.output.exists(), "refusing to overwrite audit")
    report = audit(args.directory, read(args.expected_recipe), args.hardware_profile, args.engine, args.pin_mapping, args.writable_mask)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "passed_cases", "failed_cases")}))
    return 0 if report["status"] == "qualified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
