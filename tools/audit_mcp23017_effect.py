#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Adversarial audit of a completed MCP23017 public-pin experiment receipt.

Reads an explicit experiment directory. All corruption occurs in private copies
inside a fresh output directory; original evidence is never modified. This tests
receipt validation, not human debugging benefit or additional RTL behaviors.
"""

import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_mcp23017_effect import assess, workload


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


def semantic_checks(rows, traces):
    checks = []

    def check(name, actual, expected):
        checks.append(dict(name=name, actual=actual, expected=expected,
                           passed=actual == expected))

    for row in rows:
        spec = row["spec"]
        name = spec["id"]
        trace = traces[name]
        # Resolve IRQ changes independently from the recorded public pad state.
        # Exclude the first observation, which establishes the initial level.
        pin_irq = []
        previous = None
        for record in trace["pin_changes"]:
            level = (record["resolved"] >> 2) & 1
            if previous is not None and level != previous:
                pin_irq.append([record["cycle"], level])
            previous = level
        check(name + ":raw_pin_irq_binding", pin_irq,
              [[e["cycle"], e["level"]] for e in trace["irq_edges"]])
        if spec.get("control") == "stale":
            # The measured guarantee ends before cleanup STOP releases outputs.
            pending = trace["responses"][-1]
            check(name + ":stale_no_grant_or_launch",
                  ["grant" in pending, "launch_cycle" in pending], [False, False])
            continue
        for index, response in enumerate(trace["responses"]):
            grant = response["grant"]
            commits = [e for e in trace["effect_edges"]
                       if e["grant"]["identifier"] == grant["identifier"]]
            check(name + f":one_commit_{index}", len(commits), 1)
            if len(commits) == 1:
                commit = commits[0]
                check(name + f":grant_commit_binding_{index}",
                      [commit["grant"], commit["effect"]], [grant, grant["effect"]])
                check(name + f":grant_before_launch_before_effect_{index}",
                      response["proposal"]["cycle"] <= grant["cycle"]
                      < response["launch_cycle"] < commit["cycle"]
                      < grant["expires_at"], True)
        if (spec["mode"] != "paired" or spec["dump"] != "dump"
                or spec["event"] != "event"):
            continue
        disagreements = [(i, response) for i, response in enumerate(trace["responses"])
                         if response["effect_divergent"]]
        check(name + ":one_effect_disagreement", len(disagreements), 1)
        if len(disagreements) != 1:
            continue
        index, response = disagreements[0]
        candidates = dict(response["proposal"]["candidates"])
        expected_boundary = dict(register=16, byte_index=0, edge="falling",
                                 kind="last_data_bit")
        check(name + ":identical_payload", response["data_divergent"], False)
        check(name + ":candidate_names", sorted(candidates),
              ["nonclearing_mock", "read_clears_irq"])
        for personality, consumes in (("read_clears_irq", True), ("nonclearing_mock", False)):
            check(name + ":effect_" + personality, candidates.get(personality),
                  dict(response=1, irq_before=True, irq_after=not consumes,
                       consumed_event=1 if consumes else None, boundary=expected_boundary))
        check(name + ":correct_application_site",
              trace["transfers"][index // 2]["request"]["phase"],
              "dump" if spec["driver"] == "old" else "handler")
        check(name + ":selected_candidate", response["grant"]["personality"], spec["selected"])
    return checks


def mutate(name, row, trace):
    """Alter one semantic claim while retaining ordinary receipt structure."""
    native = lambda kind: next(x["payload"] for x in trace["native_ipc"]
                              if x["direction"] == "request" and x["payload"]["kind"] == kind)
    rising = next(e for e in trace["irq_edges"] if e["level"] == 1)
    clear = next(e for e in trace["effect_edges"] if e["effect"]["irq_before"]
                 and not e["effect"]["irq_after"])
    if name == "extra_irq_pulse":
        trace["irq_edges"] += [dict(cycle=rising["cycle"] + 20, level=0, initializing=False),
                               dict(cycle=rising["cycle"] + 21, level=1, initializing=False)]
    elif name == "late_irq_clear":
        rising["cycle"] = clear["cycle"] + 13
    elif name == "early_irq_clear":
        rising["cycle"] = clear["cycle"] - 1
    elif name == "missing_irq_clear":
        trace["irq_edges"] = [e for e in trace["irq_edges"] if e["level"] != 1]
    elif name == "native_value":
        native("bus_read")["value"] ^= 1
    elif name == "native_bytes":
        native("bus_read")["bytes"][0] ^= 1
    elif name == "native_irq":
        native("bus_read")["irq_after"] ^= 1
    elif name == "native_register":
        native("bus_read")["register"] += 2
    elif name == "native_phase":
        native("bus_read")["phase"] = "unexpected_phase"
    elif name == "request_binding":
        native("bus_read_request")["register"] += 2
    elif name == "wire_reply":
        next(x["payload"] for x in trace["native_ipc"] if x["direction"] == "reply")[0] ^= 1
    elif name == "summary_binding":
        trace["native_final"] = dict(trace["native_final"], reads=999)
    elif name in ("summary_identity", "summary_reads", "summary_locks"):
        final = copy.deepcopy(row["final"])
        if name == "summary_identity":
            final["variant"] = "fixed"
        elif name == "summary_reads":
            final["reads"] += 1
        else:
            final["lock_releases"][0] += 1
        row["final"] = final
        trace["native_final"] = copy.deepcopy(final)
        record = next(x for x in trace["native_ipc"] if x["direction"] == "request"
                      and x["payload"]["kind"] == "summary")
        record["payload"] = copy.deepcopy(final)
    elif name == "extra_notification":
        trace["native_ipc"].append(dict(direction="request", cycle=rising["cycle"],
                                       payload=dict(kind="notification", phase="handler", pin=0)))
    else:
        raise ValueError(name)


MUTATIONS = {
    "extra_irq_pulse": "clear_count", "late_irq_clear": "ordered_clear_timing_0",
    "early_irq_clear": "ordered_clear_timing_0", "missing_irq_clear": "clear_count",
    "native_value": "native_wire_value_0", "native_bytes": "native_wire_read_0",
    "native_irq": "native_wire_read_0", "native_register": "native_wire_read_0",
    "native_phase": "native_wire_read_0", "request_binding": "request_binding",
    "wire_reply": "wire_replies", "summary_binding": "summary_binding",
    "summary_identity": "case_identity", "summary_reads": "summary_reads",
    "summary_locks": "locks", "extra_notification": "notification_count",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    experiment, output = args.experiment.resolve(), args.output.resolve()
    if ROOT / "build" not in output.parents:
        parser.error("Use a fresh output directory under this repository's build/")
    output.mkdir(parents=True, exist_ok=False)
    rows = json.loads((experiment / "observations.json").read_text())
    traces = {r["spec"]["id"]: json.loads((experiment / r["trace"]).read_text()) for r in rows}
    sources = [experiment / "report.json", experiment / "observations.json"]
    sources += [experiment / r["trace"] for r in rows]
    hashes = {str(p): sha(p) for p in sources}
    audit = dict(schema="mcp23017-receipt-adversarial-audit-v1", status="incomplete",
                 original_sha256=hashes,
                 code_sha256={str(p.relative_to(ROOT)): sha(p) for p in
                    (Path(__file__).resolve(), ROOT / "tools/check_mcp23017_effect.py")},
                 scope="Completed digital receipt checks; corruption is confined to copies.",
                 limitations=["No additional RTL simulation or developer-productivity measurement.",
                              "Stale rejection ends before cleanup STOP; released IRQ afterward is outside this audit."])
    write(output / "audit.json", audit)
    positive = assess(experiment, rows) + semantic_checks(rows, traces)
    positive.append(dict(name="complete_workload", passed=[r["spec"] for r in rows] == workload()["cases"]))
    original_report = json.loads((experiment / "report.json").read_text())
    positive.append(dict(name="completed_original_report", passed=original_report["status"] == "passed"))
    positive.append(dict(name="report_observations_binding", passed=original_report["cases"] == rows))
    declared_inputs = original_report["input_sha256"]
    positive.append(dict(name="input_manifest_binding", passed=declared_inputs ==
                         json.loads((experiment / "source_hashes.json").read_text())))
    for name, digest in declared_inputs.items():
        positive.append(dict(name="source_snapshot:" + name,
                             passed=sha(experiment / "source" / name) == digest))
        positive.append(dict(name="current_source:" + name,
                             passed=sha(ROOT / name) == digest))
    for name, digest in original_report["artifacts"].items():
        positive.append(dict(name="artifact_hash:" + name,
                             passed=sha(experiment / name) == digest))
    audit["positive_checks"] = positive
    if not all(x["passed"] for x in positive):
        audit["status"] = "failed_positive_control"
        write(output / "audit.json", audit)
        return 1
    baseline = next(r for r in rows if r["spec"]["id"] == "old_read_clears_irq_fixed_0")
    results = []
    for name, detector in MUTATIONS.items():
        row, trace = copy.deepcopy(baseline), copy.deepcopy(traces[baseline["spec"]["id"]])
        mutate(name, row, trace)
        case = output / "mutations" / name
        write(case / row["trace"], trace)
        write(case / "observations.json", [row])
        checks = assess(case, [row])
        failed = [x["name"] for x in checks if not x["passed"]]
        expected = row["spec"]["id"] + ":" + detector
        results.append(dict(name=name, expected_detector=expected,
                            failed_checks=failed, rejected=expected in failed))
        write(case / "checks.json", checks)
    audit.update(mutations=results, originals_unchanged=hashes == {str(p): sha(p) for p in sources})
    audit["status"] = "passed" if audit["originals_unchanged"] and all(r["rejected"] for r in results) else "failed"
    write(output / "audit.json", audit)
    print(json.dumps(dict(status=audit["status"], positive_checks=len(positive),
                         rejected=sum(r["rejected"] for r in results), mutations=len(results),
                         audit=str(output / "audit.json"))))
    return 0 if audit["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
