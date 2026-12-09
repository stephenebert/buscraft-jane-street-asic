#!/usr/bin/env python3
"""Independently audit the bounded serial-origin gate and six asymmetric runs.

Reconstruct consumed input epochs from resolved pin history two clocks earlier,
then evaluate every live origin as a numeric bit and compare with the executable
interpreter. This checks semantics on the declared stable waveform, not RTL,
analog sampling, arbitrary intra-epoch changes, or synthesized storage costs.
The audit also validates the saved gate's source hashes and exported query
prefixes. It writes only results/serial_origin_audit.json.
"""

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.serial_origin_gate import program, waveform
from experiments.serial_origin_model import Shadow, replay
from tools.program_timing import ProgramMachine


# Independently stated packed event format from the experiment contract.
RECORD_BITS = {"IN": 22, "COPY": 4, "SHIFT": 7, "LOAD": 11,
               "OUT": 7, "DIR": 7, "SET": 7, "RELEASE": 3}


def require(condition, explanation):
    if not condition:
        raise AssertionError(explanation)


def file_hash(name):
    return hashlib.sha256((ROOT / name).read_bytes()).hexdigest()


def audit_exported_report(report):
    for name, expected in report["source_sha256"].items():
        require(file_hash(name) == expected, "stale gate source: " + name)
    checks = []
    for case in report["cases"]:
        for variant in ("corrected", "faulty"):
            result = case[variant]
            query = result["first_response_query"]
            first, completed = query["trace"], result["completed_trace"]
            for trace in (first, completed):
                require(len(trace["events"]) == trace["event_count"],
                        "exported event count mismatch")
                require(sum(RECORD_BITS[event[0]] for event in trace["events"])
                        == trace["payload_bits"], "exported payload size mismatch")
            require(completed["events"][:first["event_count"]] == first["events"],
                    "first query is not a completed-trace prefix")
            for events, snapshot in (
                    (first["events"], query["live_origins_lsb_first"]),
                    (completed["events"], result["final_origins_lsb_first"])):
                rebuilt = {name: [origin._asdict() for origin in labels]
                           for name, labels in replay(events).items()}
                require(rebuilt == snapshot, "exported trace reconstructs wrong query")
            checks.append({"case": case["name"], "variant": variant,
                           "first_query_event_count": first["event_count"],
                           "first_query_payload_bits": first["payload_bits"],
                           "completed_event_count": completed["event_count"],
                           "completed_payload_bits": completed["payload_bits"],
                           "passed": True})
    return checks


def audit_execution(kind, commands, faulty):
    words = program(kind, faulty).words
    changes, response_ticks, end = waveform(commands)
    core, shadow = ProgramMachine(words, initial_inputs=10), Shadow()
    raw, previous_consumed, frame, edge = 8, 10, 0, 0
    resolved_history, acquired_values = [], {}
    input_epoch_checks = vector_value_checks = consumed_stage_checks = 0
    response = []
    for tick in range(end + 1):
        raw = changes.get(tick, raw)
        resolved = (raw | 2) & ~(core.direction & ~core.output)
        resolved_history.append(resolved)
        consumed = 10 if tick < 2 else resolved_history[tick - 2]
        require(core.sync == consumed, "consumed sample does not match history[t-2]")
        consumed_stage_checks += 1

        # This reference uses resolved wire history, not Shadow's epoch state.
        selected = not bool(consumed & 8)
        if previous_consumed & 8 and selected:
            frame += 1
            edge = 0
        if selected and not previous_consumed & 4 and consumed & 4:
            edge += 1
        previous_consumed = consumed
        require(frame < 256 and edge < 256, "audit exceeds bounded capture domain")

        event_count = len(shadow.events)
        shadow.step(core, resolved)
        require(shadow.valid, "unexpected invalid capture")
        if len(shadow.events) > event_count and shadow.events[-1][0] == "IN":
            _, recorded_frame, recorded_edge, pin, _ = shadow.events[-1]
            require((recorded_frame, recorded_edge) == (frame, edge),
                    "IN origin uses the wrong consumed clock/frame epoch")
            key, value = (recorded_frame, recorded_edge, pin), (consumed >> pin) & 1
            require(key not in acquired_values or acquired_values[key] == value,
                    "waveform violates stable-value-per-acquisition-epoch assumption")
            acquired_values[key] = value
            input_epoch_checks += 1

        vectors = shadow.snapshot()
        for name, numeric in (("rx", core.rx), ("tx", core.tx),
                              ("output", core.output), ("oe", core.direction)):
            reconstructed = 0
            for bit, origin in enumerate(vectors[name]):
                if origin.kind == "constant":
                    source = origin.value
                else:
                    require(origin.kind == "pin", "unsupported source class")
                    source = acquired_values[(origin.frame, origin.edge, origin.pin)]
                reconstructed |= (source ^ origin.inverted) << bit
            require(reconstructed == numeric,
                    f"tag-to-value mismatch: {kind} faulty={faulty} tick={tick} {name}")
            vector_value_checks += 1
        if tick in response_ticks:
            response.append((core.output >> 1) & 1 if core.direction & 2 else 1)

    return {"case": kind, "faulty": faulty, "commands": commands,
            "program_words_sha256": hashlib.sha256(
                json.dumps(words, sort_keys=True).encode()).hexdigest(),
            "ticks": end + 1, "consumed_stage_checks": consumed_stage_checks,
            "input_epoch_checks": input_epoch_checks,
            "tag_to_numeric_vector_checks": vector_value_checks,
            "observed_response": sum(bit << (7 - i) for i, bit in enumerate(response)),
            "passed": True}


def main():
    gate_path = "results/serial_origin_gate.json"
    gate = json.loads((ROOT / gate_path).read_text())
    files = sorted(set(gate["source_sha256"]) | {
        "experiments/serial_origin_audit.py", gate_path})
    initial_hashes = {name: file_hash(name) for name in files}
    exported = audit_exported_report(gate)
    runs = [audit_execution(kind, commands, faulty)
            for kind, commands in (("duplicate_sample", [0x96]),
                                   ("stale_frame", [0x96, 0x69]),
                                   ("missing_reverse", [0x96]))
            for faulty in (False, True)]
    require(initial_hashes == {name: file_hash(name) for name in files},
            "an audited source changed during execution")
    result = {
        "schema": 1, "date": "2026-09-23", "passed": True,
        "scope": "Read-only semantic audit of saved gate plus six bounded asymmetric executable-model runs",
        "source_sha256": initial_hashes, "exported_query_checks": exported,
        "asymmetric_executions": runs,
        "totals": {"executions": len(runs), "exported_variants": len(exported),
                   **{key: sum(run[key] for run in runs) for key in (
                       "consumed_stage_checks", "input_epoch_checks",
                       "tag_to_numeric_vector_checks")}},
        "limitations": [
            "Uses the existing executable interpreter and fixed waveform generator; not independent RTL validation.",
            "Input epochs are independently derived from resolved pin history with ideal fixed two-cycle sampling.",
            "The checked waveform keeps acquired values consistent within each pin/frame/edge epoch. These labels are not unique physical sample identities and need not distinguish arbitrary changes within an epoch.",
            "No host writes, resume, counter exhaustion, metastability, asynchronous uncertainty or additional protocols are exercised by these six runs.",
            "Checks direct bit lineage only, not branch/control dependence or electrical pad causality.",
            "No area, timing, storage-circuit or originality advantage follows from these checks."
        ]}
    target = ROOT / "results/serial_origin_audit.json"
    target.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"passed": True, **result["totals"], "result": str(target),
                      "audit_sha256": initial_hashes["experiments/serial_origin_audit.py"],
                      "gate_report_sha256": initial_hashes[gate_path]}, indent=2))


if __name__ == "__main__":
    main()
