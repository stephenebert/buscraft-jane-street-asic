#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independently audit transaction-lifetime traces from raw public-pin CSVs.

This auditor imports no stimulus generator, recipe compiler or simulation code.
I2C decoding permits complete one-byte and two-byte reads with controller NACK
and STOP. Evidence validity and firmware requirement failures are separate.
"""
import argparse
import copy
import csv
import hashlib
import json
from pathlib import Path

PLAN_SHA256 = "a2f14e7832154019e8e024e2370ff1f5dada506381504713cd49c6772a9dd773"
TRACES = ("full_target", "short_then_idle", "short_then_unrelated", "short_then_target")
ROW_FIELDS = ("t_ps", "sda", "scl", "event", "irq_n", "stimulus_drive", "output_mask",
              "output_value", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe", "rst_n", "ena", "host")
PRODUCTION = {
    "src/project.v": "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
    "experiments/robust_trigger/program.py": "1d21251834313cff74a41af0066395ca858efffee79c8f062fdcd9ca855f032c",
    "experiments/robust_trigger/tempo_program.py": "ee33ba46f9b1db5b90740d1cc9ed88bcf96f6b3286a70e43f8110c91fd591d2f",
    "experiments/robust_trigger/stimulus.py": "f53093fad50e1153443ea53c2038fd9b4a1cf156b2b43ecd9c60e29abd7f4f8a",
    "experiments/robust_trigger/run.py": "6b4d3f4565414b918eb0befa73ad5c94f1902a92a9b88a7d5973cad930f09df8",
}
TEMPO = {
    "tt_um_protocol_emulator.v": "9fe37c88a66fe2d29199c7369414f09d7de2386c08071b1d5f0356340ff7ffbc",
    "tempo_core.v": "bebf84addbd0ed6131f4051b37f2668e27a4d363a180b98699dd395591578447",
    "tempo_fifo.v": "bdc3ef57493d891d0cef0525be956996d7d98d51688739dfdba6d85bf77cc183",
}
ORIGINAL_PROGRAM = {
    "ours": "088a76b03b45abb249685d78fde07d0880be8eae28de1f29ee9b70f0b2311cae",
    "tempo": "eed87441bb0ce5a40265f6a38062308a58224ee383e10498a3b21b1544d0a6ad",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def decode(rows):
    """Decode START/repeated-START/STOP, full data bytes and ACK/NACK.

    Adapted from the existing independent raw-wire observer, with no assumption
    about the number of data bytes. A sole unclosed framing clock after a full
    ACK is permitted; incomplete data/ACK pulses are rejected.
    """
    frames, active = [], None
    for a, b in zip(rows, rows[1:]):
        t = b["t_ps"]
        start = a["scl"] == b["scl"] == 1 and a["sda"] == 1 and b["sda"] == 0
        stop = a["scl"] == b["scl"] == 1 and a["sda"] == 0 and b["sda"] == 1
        if start or stop:
            if active is not None:
                pulses = active["pulses"]
                if len(pulses) % 9 == 1:
                    trailer = pulses.pop()
                    require("fall_ps" not in trailer and trailer["sda"] == int(start), "invalid framing clock")
                require(pulses and len(pulses) % 9 == 0, "incomplete I2C data/ACK byte")
                require(all("fall_ps" in p for p in pulses), "unclosed I2C data/ACK clock")
                values, acks = [], []
                for i in range(0, len(pulses), 9):
                    value = 0
                    for pulse in pulses[i:i + 8]:
                        value = (value << 1) | pulse["sda"]
                    values.append(value)
                    acks.append(pulses[i + 8]["sda"])
                active.update(end_ps=t, terminated_by="restart" if start else "stop", bytes=values, acks=acks)
                frames.append(active)
            else:
                require(start, "STOP outside I2C transfer")
            active = dict(begin_ps=t, pulses=[]) if start else None
        elif a["scl"] == 0 and b["scl"] == 1:
            require(active is not None, "SCL rise outside active transfer")
            active["pulses"].append(dict(rise_ps=t, sda=b["sda"]))
        elif a["scl"] == 1 and b["scl"] == 0:
            require(active is not None, "SCL fall outside active transfer")
            if active["pulses"]:
                require("fall_ps" not in active["pulses"][-1], "duplicate SCL fall")
                active["pulses"][-1]["fall_ps"] = t
        require(not (a["scl"] == 0 and b["scl"] == 1 and a["sda"] != b["sda"]),
                "SDA changed on sampling SCL rise")
    require(active is None, "unfinished I2C transfer")
    return frames


def expected_frames(trace):
    def transfer(address, count):
        return [dict(bytes=[address << 1, 0x0E], acks=[0, 0], terminated_by="restart"),
                dict(bytes=[(address << 1) | 1] + [0] * count,
                     acks=[0] * count + [1], terminated_by="stop")]
    if trace == "full_target":
        return transfer(0x20, 2)
    result = transfer(0x20, 1)
    if trace == "short_then_unrelated":
        result += transfer(0x22, 2)
    elif trace == "short_then_target":
        result += transfer(0x20, 2)
    else:
        require(trace == "short_then_idle", "unknown trace")
    return result


def audit_case(case, implementation):
    rows, spec = case["rows"], case["spec"]
    trace = spec["trace"]
    require(trace in TRACES and case["id"] == trace and spec["id"] == trace, "case identity changed")
    require(spec["recipe"] == "mcp" and spec["half_period_ps"] == 5000000 and spec["phase_ps"] == 0,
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
    require(observed == expected_frames(trace), "decoded framing/address/payload/ACK differs from frozen trace")
    half = 5000000
    require(frames[0]["begin_ps"] == 20000001, "first START timing changed")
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
    return dict(id=trace, implementation=implementation, evidence_valid=True, legal_i2c=True,
        requirement_passed=not failures, requirement_failures=failures, frames=observed,
        frame_boundaries=[dict(begin_ps=f["begin_ps"], end_ps=f["end_ps"], terminated_by=f["terminated_by"]) for f in frames],
        event_rises_ps=rises, event_falls_ps=falls, expected_window_ps=window, latency_ps=latency,
        public_rows=len(rows), clocked_bits=sum(len(f["pulses"]) for f in frames))


def provenance(directory):
    require(sha(directory / "plan.json") == PLAN_SHA256, "frozen plan changed")
    manifest = json.loads((directory / "source-manifest.json").read_text())
    for name, digest in manifest.items():
        path = Path(name)
        require(not path.is_absolute() and ".." not in path.parts, "unsafe source path")
        require(sha(directory / "source" / path) == digest, "source snapshot changed: " + name)
    for name, digest in PRODUCTION.items():
        require(manifest[name] == digest, "original source/firmware changed: " + name)
    for name, digest in TEMPO.items():
        require(manifest["vendor/src/" + name] == digest, "Tempo RTL changed")
    require(manifest["vendor/software/assembler.py"] ==
            "891669d61c6743cfeca2c1154cecccf9a19e3f9a961a522c6a95b317a77c4242", "Tempo assembler changed")
    require(manifest["vendor/LICENSE"] == manifest["LICENSE"] ==
            "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4", "source license binding changed")
    require(manifest["experiments/transaction_lifetime/plan.json"] == PLAN_SHA256, "snapshot plan changed")
    runtime = json.loads((directory / "runtime.json").read_text())
    require(runtime["Os"] == "linux" and runtime["Architecture"] == "arm64" and runtime["Id"].startswith("sha256:"),
            "runtime identity not immutable local Linux ARM64")
    execution = json.loads((directory / "execution.json").read_text())
    require(execution["status"] == "simulation_complete" and execution["cases"] == 8 and
            execution["source_unchanged"] is True and execution["plan_sha256"] == PLAN_SHA256 and
            execution["image"] == runtime["Id"], "whole-matrix execution/source binding changed")
    require(execution["observations_sha256"] == sha(directory / "observations.json") and
            execution["stimuli_sha256"] == sha(directory / "stimuli.json"), "aggregate evidence binding changed")
    return dict(source_manifest_sha256=sha(directory / "source-manifest.json"), manifest=manifest,
                runtime=runtime, execution_sha256=sha(directory / "execution.json"))


def audit(directory):
    directory = Path(directory).resolve()
    binding = provenance(directory)
    whole_execution = json.loads((directory / "execution.json").read_text())
    whole_observations = json.loads((directory / "observations.json").read_text())
    results, records, artifacts = [], [], {}
    for implementation in ("ours", "tempo"):
        work = directory / implementation
        execution = json.loads((work / "execution.json").read_text())
        require(execution["status"] == "simulation_complete" and execution["implementation"] == implementation and
                execution["cases"] == 4 and execution in whole_execution["implementations"],
                "incomplete simulation or changed source")
        require(execution["image"] == binding["runtime"]["Id"] and execution["network"] == "none", "runtime/offline binding changed")
        require("MATRIX_COMPLETE" in (work / "simulation.log").read_text(), "matrix completion token absent")
        require(execution["generated_bench_sha256"] == sha(work / "bench.v") and
                execution["program_manifest_sha256"] == sha(work / "firmware.json"), "bench/firmware execution binding changed")
        commands = json.loads((work / "commands.json").read_text())
        rtl = ["/source/src/project.v", "/source/src/programmable_output.v"] if implementation == "ours" else [
            "/source/vendor/src/" + name for name in TEMPO]
        expected_commands = [["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
                              "/work/simulation.vvp", "/work/bench.v"] + rtl,
                             ["/opt/oss-cad-suite/bin/vvp", "/work/simulation.vvp"]]
        require(len(commands) == 2, "wrong compile/simulation command count")
        for command, expected_command in zip(commands, expected_commands):
            require(command[command.index(binding["runtime"]["Id"]) + 1:] == expected_command,
                    "compiled input list changed")
            require(command[command.index("--network") + 1] == "none" and
                    command[command.index("--host") + 1].startswith("unix:///"), "runtime not local/offline")
        firmware = json.loads((work / "firmware.json").read_text())
        require(set(firmware) == {"mcp"}, "wrong recipe image set")
        image = firmware["mcp"]
        bare = {k: v for k, v in image.items() if k != "program_sha256"}
        require(hashlib.sha256(json.dumps(bare, sort_keys=True).encode()).hexdigest() ==
                image["program_sha256"] == ORIGINAL_PROGRAM[implementation], "original loaded firmware identity changed")
        for i, engine in enumerate(image["engines"]):
            words = [int(v, 16) for v in (work / "programs" / f"mcp-{i}.hex").read_text().splitlines()]
            require(words == engine["words"], "loader hex differs from firmware record")
        observation = json.loads((work / "observations.json").read_text())
        require(observation["implementation"] == implementation and
                [c["id"] for c in observation["cases"]] == list(TRACES), "wrong case matrix")
        for case in observation["cases"]:
            require(case["program_sha256"] == image["program_sha256"], "case firmware binding changed")
            path = work / "raw" / (case["id"] + ".csv")
            with path.open() as source:
                raw = []
                for values in csv.reader(source):
                    require(len(values) == len(ROW_FIELDS), "raw CSV field count changed")
                    raw.append(dict(zip(ROW_FIELDS, map(int, values))))
            require(raw == case["rows"], "aggregated observations differ from simulator CSV")
            require(execution["raw_sha256"][path.name] == sha(path), "raw CSV execution digest changed")
            artifacts[str(path.relative_to(directory))] = sha(path)
            results.append(audit_case(case, implementation))
            records.append((implementation, case))
        for name in ("bench.v", "compile.log", "simulation.log", "execution.json", "firmware.json", "observations.json", "commands.json"):
            artifacts[str((work / name).relative_to(directory))] = sha(work / name)
    require(whole_observations["cases"] == [dict(implementation=implementation, **case)
                                           for implementation, case in records], "top-level cases differ from raw engine records")
    for trace in TRACES:
        pair = [c for implementation, c in records if c["id"] == trace]
        def wire(c):
            changes = []
            for r in c["rows"]:
                state = r["sda"], r["scl"]
                if not changes or state != changes[-1][1]:
                    changes.append((r["t_ps"], state))
            return changes
        require(wire(pair[0]) == wire(pair[1]), "implementations did not receive identical bus traffic")
    controls = corruption_controls(records)
    return dict(schema="transaction-lifetime-independent-audit-v1", audit_passed=True,
        requirements_passed=all(r["requirement_passed"] for r in results), cases=results,
        outcomes={impl: dict(passed=sum(r["requirement_passed"] for r in results if r["implementation"] == impl),
                            failed=sum(not r["requirement_passed"] for r in results if r["implementation"] == impl))
                  for impl in ("ours", "tempo")},
        total_cases=len(results), legal_cases=sum(r["legal_i2c"] for r in results),
        public_rows=sum(r["public_rows"] for r in results), identical_external_traffic=True,
        provenance=binding, artifacts_sha256=artifacts, corruption_controls=controls,
        auditor_sha256=sha(__file__), plan_sha256=PLAN_SHA256,
        limits=["Hypothesis derived by source inspection; this is not automated discovery or minimization.",
                "Digital external traffic and unchanged firmware on RTL, not native-driver or silicon execution.",
                "Four traces at one cadence and phase; no overall competitor or novel-method conclusion."])


def corruption_controls(records):
    original = next(c for implementation, c in records if implementation == "ours" and c["id"] == "short_then_idle")
    controls = {}
    for name in ("host_changed", "false_read_length", "illegal_scl_high"):
        case = copy.deepcopy(original)
        if name == "host_changed":
            case["rows"][-1]["ui_in"] ^= 1
        elif name == "false_read_length":
            case["spec"]["trace"] = case["spec"]["id"] = case["id"] = "full_target"
        else:
            frame = decode(case["rows"])[0]
            boundary = frame["pulses"][3]["fall_ps"]
            for r in case["rows"]:
                if r["t_ps"] >= boundary:
                    r["t_ps"] += 50000
        try:
            audit_case(case, "ours")
        except (ValueError, KeyError, IndexError, TypeError) as error:
            controls[name] = dict(rejected=True, reason=str(error))
        else:
            raise ValueError("invalid evidence accepted: " + name)
    return controls


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "refusing to overwrite an audit")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    copy_path = args.output.with_name(args.output.stem + "-source.py")
    require(not copy_path.exists(), "refusing to overwrite auditor snapshot")
    copy_path.write_bytes(Path(__file__).read_bytes())
    try:
        report = audit(args.directory)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        report = dict(schema="transaction-lifetime-independent-audit-v1", audit_passed=False,
                      error=str(error), auditor_sha256=sha(__file__))
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("audit_passed", "requirements_passed", "outcomes", "error") if k in report}))
    raise SystemExit(0 if report["audit_passed"] else 1)
