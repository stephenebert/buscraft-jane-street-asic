#!/usr/bin/env python3
"""Prepare and score a frozen report-assisted diagnosis pilot, not a live trial."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "C07": ("fixed_fixed_busy", "paired_fixed_busy_0", "retry_recovers", "no_driver_change_needed"),
    "C12": ("stuck_busy_fixed", "stuck_busy_fixed", "persistent_busy_fault", "check_device_busy_fault"),
    "C31": ("fixed_old_busy", "paired_old_busy_0", "retry_deadline_exit", "repair_retry_policy"),
    "C44": ("normal_sleep_old", "normal_sleep_old", "retry_recovers", "no_driver_change_needed"),
}
CONTROLS = {
    "H19": ("normal_sleep_fixed", "drv-T; finite busy model; actual sleep 1 ms; no extra hold or initial delay."),
    "H02": ("ready_before_read_fixed", "drv-T; finite busy model; wait 4 ms after writing before calling read; actual sleep, if requested, 5 ms."),
    "H36": ("paired_old_instant_4096", "drv-K; start both models; at their first disputed response wait 4096 extra clocks, then select instant; actual sleep, if requested, 5 ms."),
    "H28": ("stale_choice_rejected", "drv-T; start both models; at the first disputed response wait 40000 extra clocks, then attempt the original busy NACK proposal without regenerating it. Authorization errors abort the session. Actual sleep, if requested, 5 ms."),
}
ALIASES = {"old": "drv-K", "fixed": "drv-T"}
SCHEMA = {
    "cases": {k: {"cause": "retry_deadline_exit|retry_recovers|persistent_busy_fault", "next_action": "repair_retry_policy|no_driver_change_needed|check_device_busy_fault", "evidence": "brief source/trace explanation"} for k in CASES},
    "controls": {k: {"disposition": "completed|driver_error|aborted", "reported_completed_read_attempts": "integer, or null if no final native result", "reason": "brief explanation"} for k in CONTROLS},
    "protocol": {"read_only_assigned_packet": True, "used_external_information": False, "prior_recognition": "state any recognition of the code or bug", "files_read": ["assigned packet path"]},
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, data):
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def load_viewer():
    spec = importlib.util.spec_from_file_location("pilot_viewer", ROOT / "demo/eeprom-breakpoint/build_page.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def neutral(value):
    if isinstance(value, dict):
        return {k: neutral(v) for k, v in value.items()}
    if isinstance(value, list):
        return [neutral(v) for v in value]
    return ALIASES.get(value, value) if isinstance(value, str) else value


def observations(case, trace):
    return neutral({
        "driver": case["driver"], "actual_sleep_ms": case["sleep_ms"],
        "wire": case["wire"], "driver_ipc": trace["driver_ipc"],
        "final_model_states": trace["model_states"],
        "programming_duration_clocks": None if case["id"] == "stuck_busy_fixed" else 40000,
        "programming_never_completes": case["id"] == "stuck_busy_fixed",
    })


def first_difference(left, right):
    for segment, (a, b) in enumerate(zip(left["wire"], right["wire"])):
        for byte, ((av, aa), (bv, ba)) in enumerate(zip(zip(a["bytes"], a["acks"]), zip(b["bytes"], b["acks"]))):
            if (av, aa) != (bv, ba):
                return {"segment_zero_based": segment, "byte_zero_based": byte,
                        "selected": {"value": av, "ack_bit": aa, "cycle": a["byte_cycles"][byte]},
                        "instant_reference": {"value": bv, "ack_bit": ba, "cycle": b["byte_cycles"][byte]}}
    raise ValueError("expected an aligned recorded difference")


def prepare(args):
    out = args.output.resolve()
    if out.exists():
        raise ValueError("refuse existing output directory")
    report_path = args.report.resolve()
    report, _, cases, trace_paths, report_hash, _ = load_viewer().load_record(report_path)
    base = report_path.parent
    traces = {k: json.loads(p.read_text()) for k, p in trace_paths.items()}
    input_hashes = {str(report_path.relative_to(ROOT)): report_hash}
    def bind(path):
        input_hashes[str(path.relative_to(ROOT))] = digest(path)
    model_path = ROOT / "experiments/eeprom_breakpoint.py"
    bind(model_path)
    model_text = model_path.read_text()
    model_excerpt = model_text[model_text.index("@dataclass(frozen=True)\nclass ModelState:"):model_text.index("@dataclass(frozen=True)\nclass InputEvent:")]
    common = """# Recorded EEPROM diagnostic task

This is a report-only task. No live reruns are available. Diagnose the four
recorded cases and predict the four separate controls, whose outputs are withheld.
Do not assume that a differing ACK is a driver fault. Choose the cause of the
observed outcome and the next action for that outcome; a successful trace does
not prove the driver correct for every untested condition.

The CPU clock is 20 MHz (20000 clocks/ms). ACK is bit 0; NACK is bit 1.
Every invocation writes CA to word 03 on device 50 hex, then reads one byte.
The initial byte is 35 hex. The native driver timeout is 4 ms. Requested sleeps
are 1 ms; actual modeled sleeps are recorded. Uptime is integer milliseconds.
The device's finite programming time is 40000 clocks after write STOP. The
instant model commits at STOP. Programming time continues during bus holds.
The never-completing condition is an explicit device fault, outside that bound.
The C functions are authentic isolated driver functions with platform shims,
not a complete OS. Native outcomes are recorded from pin-decoded transfers.

Both configurations receive decoded traces, timestamps, final model state,
actual driver and model source, an instant-model reference for each driver,
and automatic ordinal alignment of the first differing byte/ACK. These are
observations and source, not an explanation of which driver policy is preferable.
Two case records come from ordinary fixed-model runs; two are decoded records
from selected-model controls. Both configurations receive identical common data.

For predictions involving held replies: the host advances model time before
authorization and launch. It refuses a response inconsistent with current model
state, or one expiring inside its 256-clock launch guard. An authorization error
aborts the session; this fixture does not regenerate a proposal automatically.
The reported_completed_read_attempts field is null when the session aborts
without a final native result, even if a read was pending.

Driver copyright: 2019 Vestas Wind Systems A/S; Apache-2.0. Provenance headers
are withheld to avoid revealing historical labels; all function bodies below
are unchanged. Full provenance and license are retained by the study organizer.
Model source is project Apache-2.0. This packet must not be redistributed without
its companion attribution/license archive.

"""
    for version, alias in ALIASES.items():
        p = base / f"drivers/{version}/at24_driver_extracted.inc"
        bind(p)
        source = p.read_text()
        # Remove only the provenance preamble, retaining complete unchanged functions.
        body = source[source.index("static size_t "):]
        common += f"## {alias} source\n```c\n{body}```\n"
    common += "## Model source\nConstants: ADDRESS=0x50; WRITE_CLOCKS=40000; PERSONALITIES=('instant','busy').\n_byte validates 0..255. SessionError and StaleProposalError are exceptions.\n```python\n" + model_excerpt + "```\n"
    for version, alias in ALIASES.items():
        identity = f"fixed_{version}_instant"
        bind(trace_paths[identity])
        common += f"## Instant reference for {alias}\n" + json.dumps(observations(cases[identity], traces[identity]), separators=(",", ":")) + "\n"
    treatment = "## Additional recorded pre-response observations\nThese are observations of holds and authorization, not live interactive access.\n"
    answer = {"cases": {}, "controls": {}}
    bindings = {}
    for label, (identity, paired, cause, action) in CASES.items():
        bind(trace_paths[identity]); bind(trace_paths[paired])
        case, trace = cases[identity], traces[identity]
        common += f"## Case {label}\n" + json.dumps(observations(case, trace), separators=(",", ":")) + "\n"
        reference = cases[f"fixed_{case['driver']}_instant"]
        common += "Automatic alignment: " + json.dumps(first_difference(case, reference)) + "\n"
        first = [x for x in traces[paired]["responses"] if x["divergent"]]
        assert len(first) == 1
        treatment += label + ": " + json.dumps(first[0], separators=(",", ":")) + "\n"
        answer["cases"][label] = {"cause": cause, "next_action": action}
        bindings[label] = {"common": identity, "additional": paired}
    common += "## Withheld controls (fresh invocations)\n"
    for label, (identity, description) in CONTROLS.items():
        bind(trace_paths[identity])
        common += f"{label}: {description}\n"
        c = cases[identity]
        answer["controls"][label] = {"disposition": "aborted" if c["outcome"] == "expected_rejection" else c["outcome"],
                                     "reported_completed_read_attempts": None if c["driver_final"] is None else c["driver_final"]["read_attempts"]}
        bindings[label] = {"withheld": identity}
    common += "## Answer JSON schema\n" + json.dumps(SCHEMA, indent=2) + "\nUse exact enum values; provide reasons in your own words.\n"
    out.mkdir(parents=True)
    (out / "common.md").write_text(common)
    dump(out / "answer-key.json", answer)
    assignments = {"A1": "baseline", "B1": "breakpoint", "B2": "breakpoint", "A2": "baseline"}
    packets = {}
    for name, arm in assignments.items():
        path = out / name
        path.mkdir()
        packet = common + (treatment if arm == "breakpoint" else "")
        assert len(packet.encode()) <= 40000
        (path / "packet.md").write_text(packet)
        packets[name] = {"arm": arm, "path": str((path / "packet.md").relative_to(ROOT)), "bytes": len(packet.encode()), "sha256": digest(path / "packet.md")}
    for filename in ("LICENSE.Apache-2.0", "ATTRIBUTION.txt"):
        p = base / "drivers" / filename
        bind(p)
        (out / filename).write_bytes(p.read_bytes())
    manifest = {"schema": "diagnostic-report-pilot-inputs-v1", "evidence_source_commit": report["source_revision"],
                "preparation_base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "input_sha256": input_hashes, "case_bindings": bindings, "packets": packets,
                "common_sha256": digest(out / "common.md"), "answer_key_sha256": digest(out / "answer-key.json"),
                "builder_sha256": digest(Path(__file__)), "source_report_verified_by_existing_viewer": True,
                "scope": "Report-assisted AI diagnostic pilot; no new RTL execution or live emulator comparison."}
    dump(out / "manifest.json", manifest)
    print(json.dumps({"output": str(out), "packets": packets}, indent=2))


def score(args):
    root = args.directory.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    key = json.loads((root / "answer-key.json").read_text())
    assert digest(root / "answer-key.json") == manifest["answer_key_sha256"]
    scores = {}
    def unique_object(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("duplicate JSON key: " + k)
            result[k] = v
        return result
    for name, spec in manifest["packets"].items():
        assert digest(ROOT / spec["path"]) == spec["sha256"]
        path = root / name / "answer.json"
        parse_error = None
        try:
            response = json.loads(path.read_text(), object_pairs_hook=unique_object)
            if not isinstance(response, dict):
                raise ValueError("answer is not an object")
        except (ValueError, OSError) as error:
            parse_error = str(error)
            response = {}
        fields = []
        schema_valid = set(response) == {"cases", "controls", "protocol"}
        for section, rows in key.items():
            supplied = response.get(section, {})
            if not isinstance(supplied, dict):
                supplied = {}
            schema_valid = schema_valid and set(supplied) == set(rows)
            for identity, expected in rows.items():
                item = supplied.get(identity, {})
                if not isinstance(item, dict):
                    item = {}
                for field, value in expected.items():
                    actual = item.get(field, "MISSING")
                    fields.append({"section": section, "id": identity, "field": field, "expected": value,
                                   "actual": actual, "correct": type(actual) is type(value) and actual == value})
        protocol = response.get("protocol", {})
        if not isinstance(protocol, dict):
            protocol = {}
        within_protocol = schema_valid and protocol.get("read_only_assigned_packet") is True and protocol.get("used_external_information") is False
        prose_parts = []
        for section, field in (("cases", "evidence"), ("controls", "reason")):
            rows = response.get(section, {})
            if isinstance(rows, dict):
                prose_parts.extend(str(x.get(field, "")) for x in rows.values() if isinstance(x, dict))
        prose_parts.append(str(protocol.get("prior_recognition", "")))
        prose = " ".join(prose_parts)
        words = len(prose.split())
        within_protocol = within_protocol and words <= 450 and protocol.get("files_read") == [str((root / name / "packet.md"))]
        scores[name] = {"arm": spec["arm"], "points": sum(x["correct"] for x in fields), "maximum": 16,
                        "fields": fields, "prose_words": words, "protocol_self_report_valid": within_protocol,
                        "answer_sha256": digest(path) if path.exists() else None, "parse_error": parse_error,
                        "schema_valid": schema_valid,
                        "wrong_actions": sum(not x["correct"] for x in fields if x["field"] == "next_action")}
    means = {arm: sum(x["points"] for x in scores.values() if x["arm"] == arm) / 2 for arm in ("baseline", "breakpoint")}
    actions = {arm: sum(x["wrong_actions"] for x in scores.values() if x["arm"] == arm) for arm in means}
    valid = all(x["protocol_self_report_valid"] for x in scores.values())
    favorable = valid and means["breakpoint"] > means["baseline"] and actions["breakpoint"] <= actions["baseline"]
    result = {"schema": "diagnostic-report-pilot-score-v1", "scores": scores, "mean_points": means,
              "wrong_actions": actions, "protocol_self_reports_valid": valid, "descriptive_favorable_criterion_met": favorable,
              "conclusion": "descriptive_favorable_pilot_only" if favorable else "no_demonstrated_diagnostic_advantage" if valid else "protocol_invalid_no_comparison",
              "limitations": ["Four same-model AI agents, not independent human participants or a powered statistical study.",
                              "Report access only; no live selection/rerun, no measured effort or speed advantage.",
                              "Instruction-based blinding on a shared filesystem, not access-control isolation.",
                              "A tie may reflect a ceiling effect; it does not prove equivalence in other tasks.",
                              "No award probability, universal novelty or silicon behavior inference."]}
    target = root / "scores.json"
    if target.exists():
        raise ValueError("refuse overwriting scores")
    dump(target, result)
    print(json.dumps({"mean_points": means, "conclusion": result["conclusion"]}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("score")
    p.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    (prepare if args.mode == "prepare" else score)(args)


if __name__ == "__main__":
    main()
