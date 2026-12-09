#!/usr/bin/env python3
"""Audit recorded public ports without importing the controller or ISA model."""
import argparse
import copy
import hashlib
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def edges(rows, field, old, new):
    return [b for a, b in zip(rows, rows[1:]) if a[field] == old and b[field] == new]


def audit_case(case):
    rows = case["rows"]
    require(case["completed"] is True, "controller command did not complete")
    require(len(rows) >= 4, "too few public observations")
    require(all(a["time_ps"] <= b["time_ps"] for a, b in zip(rows, rows[1:])), "time went backwards")
    require(rows[0]["time_ps"] == case["command_start_ps"], "wrong start identity")
    require(rows[-1]["time_ps"] == case["command_end_ps"], "wrong end identity")
    require(case["command_end_ps"] - case["command_start_ps"] <= 50_000_000, "command bound exceeded")
    require(not case["end_status"]["fault"] and not case["end_status"]["error"], "ASIC reported failure")
    require(rows[0]["mrst_n"] == rows[0]["men"] == rows[0]["cmd"] == 0, "missing reset boundary")
    host = (rows[0]["ui_in"], rows[0]["uio_in"] & 15)
    for row in rows:
        require(row["rst_n"] == row["ena"] == 1, "ASIC reset/deselection during command")
        require(row["al"] == 0, "controller arbitration loss")
        require((row["ui_in"], row["uio_in"] & 15) == host, "host command/data changed")
        require(row["uio_oe"] & 15 == 8, "host ownership changed")
        target_oe, target_out = row["uio_oe"] >> 4, row["uio_out"] >> 4
        require(target_oe in (0, 2), "target drove unassigned pins")
        require(not (target_oe & target_out), "target drove high")
        require(target_out == 0, "unexpected target output data")
        require(row["scl"] == int(bool(row["mscl_oe_n"]) and not bool(target_oe & 2)), "SCL resolution mismatch")
        require(row["sda"] == row["msda_oe_n"], "SDA resolution mismatch")
    for row in rows[1:]:
        require((row["mrst_n"], row["men"], row["cmd"]) == (1, 1, 4), "controller command/reset changed")
    rises, falls = edges(rows, "scl", 0, 1), edges(rows, "scl", 1, 0)
    require(len(rises) == 1 and len(falls) == 2, "not exactly one completed clock pulse")
    require(falls[0]["time_ps"] < rises[0]["time_ps"] < falls[1]["time_ps"], "bad pulse chronology")
    require(len(edges(rows, "cmd_ack", 0, 1)) == 1 and rows[-1]["cmd_ack"] == 1, "wrong completion count")
    assertions, releases = [], []
    for a, b in zip(rows, rows[1:]):
        old_oe, new_oe = (a["uio_oe"] >> 5) & 1, (b["uio_oe"] >> 5) & 1
        if not old_oe and new_oe:
            require(a["scl"] == b["scl"] == 0, "target created a falling edge from high")
            require(a["mscl_oe_n"] == b["mscl_oe_n"] == 0, "target did not start in controller LOW")
            assertions.append(b)
        if old_oe and not new_oe:
            releases.append(b)
    hold = case["hold_clocks"]
    if hold == 0:
        require(not assertions and not releases, "no-stretch control drove SCL")
        require(case["end_status"]["running"] == 1, "control trigger should remain armed")
        width = latency = 0
    else:
        require(len(assertions) == len(releases) == 1, "wrong target assertion count")
        width = releases[0]["time_ps"] - assertions[0]["time_ps"]
        require(width == hold * 50000, "downloaded assertion width mismatch")
        latency = assertions[0]["time_ps"] - falls[0]["time_ps"]
        require(150000 < latency < 300000, "unexpected event-response latency")
        require(case["end_status"]["done"] == 1 and not case["end_status"]["running"], "target failed to halt")
    high = falls[1]["time_ps"] - rises[0]["time_ps"]
    require(high > 0, "nonpositive HIGH")
    controller_releases = edges(rows, "mscl_oe_n", 0, 1)
    require(len(controller_releases) == 1, "wrong controller release count")
    extension = rises[0]["time_ps"] - controller_releases[0]["time_ps"]
    require(extension >= 0, "negative clock extension")
    return dict(phase_ps=case["phase_ps"], hold_clocks=hold, high_ps=high,
                target_assertion_ps=width, assertion_latency_ps=latency,
                actual_low_extension_ps=extension, minimum_high_satisfied=high >= 600000,
                observed_rows=len(rows))


def audit(directory):
    root = Path(__file__).resolve().parents[2]
    expected = [(phase, hold) for phase in (0, 12500, 25000, 37500) for hold in range(41)]
    execution = json.loads((directory/"execution.json").read_text())
    require([(r["revision"], r["suite_passed"], r["returncode"]) for r in execution]
            == [("old", True, 0), ("fixed", True, 0)], "missing suite execution")
    finish = json.loads((directory/"finish.json").read_text())
    require(finish == dict(returncode=0, sources_unchanged=True), "source/runtime finish failure")
    source = json.loads((directory/"source-manifest.json").read_text())
    snapshot = directory/"source"
    require(snapshot.is_dir(), "runtime source snapshot missing")
    require(all(digest(snapshot/path) == hashed for path, hashed in source.items()), "runtime source changed")
    cache_manifest = directory/"upstream/manifest.json"
    if cache_manifest.is_file():
        upstream = json.loads(cache_manifest.read_text())
        require(upstream["revision"] == {
            "old": "48d70f0d7bff743b258832ec728bec203c431bd6",
            "fixed": "8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e"}, "wrong upstream source revisions")
        require(all(digest(directory/"upstream"/path) == item["sha256"]
                    for path,item in upstream["files"].items()), "upstream source changed")
    results, raw = {}, {}
    for revision in ("old", "fixed"):
        cases = json.loads((directory/revision/"observations.json").read_text())
        raw[revision] = cases
        require([(r["phase_ps"], r["hold_clocks"]) for r in cases] == expected, "matrix identity changed")
        results[revision] = [audit_case(case) for case in cases]
    require(all(a["program"] == b["program"] for a,b in zip(raw["old"], raw["fixed"])), "unmatched programmed inputs")
    controls = {}
    original = raw["old"][20]
    for name in ("host_change", "drive_high", "width_change", "missing_pulse"):
        bad = copy.deepcopy(original)
        held = next(i for i,r in enumerate(bad["rows"]) if r["uio_oe"] & 32)
        if name == "host_change": bad["rows"][held]["ui_in"] ^= 1
        if name == "drive_high": bad["rows"][held]["uio_out"] |= 32
        if name == "width_change": bad["rows"][held]["time_ps"] += 1000
        if name == "missing_pulse":
            for r in bad["rows"]: r["scl"] = 0
        try:
            audit_case(bad)
        except ValueError as error:
            controls[name] = str(error)
        else:
            raise ValueError("corrupted receipt accepted: " + name)
    old, fixed = results["old"], results["fixed"]
    failures = [r for r in old if not r["minimum_high_satisfied"]]
    fixed_bad = [r for r in fixed if not r["minimum_high_satisfied"]]
    baseline_pass = all(r["minimum_high_satisfied"] for rev in results.values() for r in rev if r["hold_clocks"] == 0)
    gate = bool(failures) and not fixed_bad and baseline_pass
    return dict(schema="clock-stretch-race-audit-v1", pin_audit_passed=True,
                useful_conformance_failure_gate_passed=gate,
                conclusion="gate_passed" if gate else "no_600ns_violation_on_frozen_matrix",
                case_count=328, summary={rev:dict(minimum_high_ps=min(r["high_ps"] for r in rows),
                    violating_cases=sum(not r["minimum_high_satisfied"] for r in rows),
                    no_stretch_high_ps=[r["high_ps"] for r in rows if r["hold_clocks"] == 0])
                    for rev,rows in results.items()}, results=results, controls=controls,
                artifacts={str(path.relative_to(directory)):digest(path) for path in directory.rglob("*")
                    if path.is_file() and path.name != "audit.json" and "sim_build" not in path.parts},
                audit_source_sha256=digest(Path(__file__)),
                limitations=["One WRITE bit command, not an addressed I2C frame or full bus compliance.",
                             "Ideal resolved digital pins with upstream #1ns delays; no analog model.",
                             "Search, minimization and external-board deployment are not implemented.",
                             "Published shortening reproduced; predeclared conformance-failure gate can fail."])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, help="Fresh audit output; default DIRECTORY/audit.json")
    args = parser.parse_args()
    destination = args.output or args.directory/"audit.json"
    require(not destination.exists(), "refusing to overwrite an existing audit")
    result = audit(args.directory.resolve())
    destination.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({key:result[key] for key in ("pin_audit_passed", "useful_conformance_failure_gate_passed", "summary")}))
