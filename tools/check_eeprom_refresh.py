#!/usr/bin/env python3
"""Exercise explicit refresh in five fresh live RTL sessions, then audit pins.

This tests our old/new interface behavior, not competing products or human time.
Only the existing local offline Docker launcher executes the device/driver.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.audit_eeprom_breakpoint_traces import Decoded
from tools.live_eeprom_session import INPUTS

CASES = ("legacy_stale", "expired_refresh", "still_busy_refresh",
         "permanent_refresh", "near_expiry_refresh")
SOURCES = INPUTS + ("tools/check_eeprom_refresh.py",
                   "tools/audit_eeprom_breakpoint_traces.py",
                   "docs/archive/plans/held-response-refresh-plan.md")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def read(path):
    return json.loads(path.read_text())


def invoke(output, operation, *options):
    command = [sys.executable, str(ROOT / "tools/live_eeprom_session.py"),
               operation, "--output", str(output), *map(str, options)]
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=100)
    with (output.parent / (output.name + "-commands.jsonl")).open("a") as stream:
        stream.write(json.dumps(dict(command=command, code=result.returncode,
                                    stdout=result.stdout, stderr=result.stderr)) + "\n")
    require(result.returncode == 0, "CLI failed: " + result.stderr + result.stdout)
    return json.loads(result.stdout)


def send(output, action, *options):
    return invoke(output, "command", "--action", action, "--wait", 30, *options)


def wait_state(output, predicate):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        state = read(output / "state.json")
        if predicate(state):
            return state
        report = read(output / "report.json")
        require(report["status"] != "failed", "simulation failed")
        time.sleep(.05)
    raise TimeoutError("session did not reach the expected state")


def audit(name, trace, result, receipt):
    """Check receipts against separately decoded transitions; import no model."""
    wire = Decoded(trace["transitions"])
    require(not wire.violations and not trace["wire_violations"], "wire violations")
    require(trace["failure"] is None, "simulation failure")
    initial = receipt["initial"]
    old = initial["proposal"]
    require(dict(old["candidates"]) == {"instant": 0, "busy": 1}, "missing original disagreement")
    require(initial["selected"] is None, "model selected before initial hold")
    pauses = [e for e in trace["interaction_events"] if e["event"] == "paused"]
    require(len(pauses) == 1 and pauses[0]["observation"] == initial, "initial observation rewritten")
    final = result["driver_final"]
    aborted = name in ("legacy_stale", "near_expiry_refresh")
    require(bool(result["abort_reason"]) == aborted and (final is None) == aborted,
            "unexpected completion/abort")
    require(result["safety_checks_passed"] and result["cleanup_released"], "unsafe completion")
    require(result["elapsed_clocks"] < 262144, "watchdog bound changed")
    events = [e for e in trace["interaction_events"] if e["event"] == "proposal_refreshed"]
    if name == "legacy_stale":
        require(not events and receipt["continuation"]["stale_choice_rejected"], "legacy changed")
        end = receipt["advanced"]["cycle"]
    else:
        require(len(events) == 1, "missing or duplicate refresh")
        event = events[0]
        before, after = event["previous_observation"], event["observation"]
        fresh = after["proposal"]
        require(event["superseded_proposal"] == old == before["proposal"], "lost original proposal")
        require(event["proposal"] == fresh == receipt["refreshed"]["observation"]["proposal"],
                "fresh proposal evidence mismatch")
        require(fresh["identifier"] != old["identifier"], "proposal identity reused")
        require(all(fresh[k] == old[k] for k in ("revision", "event_index", "kind")),
                "refresh changed the pending input")
        require(before["cycle"] == after["cycle"] == fresh["cycle"] == event["cycle"],
                "refresh consumed device clocks")
        for key in ("history", "driver_ipc", "wire", "states", "selected", "response_index",
                    "resolved_pins", "target_enable", "target_output", "wire_violations"):
            require(before[key] == after[key], "refresh changed " + key)
        require(after["history"] == initial["history"] and after["driver_ipc"] == initial["driver_ipc"],
                "input replay or native retry during hold")
        require(after["selected"] is None and event["retired_before"] == event["retired_after"] == [],
                "refresh retired a model")
        require(after["resolved_pins"] == 1 and after["target_enable"] == 2, "hold ownership changed")
        expected = {"instant": 0, "busy": 0 if name == "expired_refresh" else 1}
        require(dict(fresh["candidates"]) == expected, "wrong refreshed candidates")
        require(fresh["cycle"] > old["cycle"], "explicit advance missing")
        end = after["cycle"]
        record = next(row for row in trace["responses"] if row.get("initial_proposal") == old)
        require(record["proposal"] == fresh and record["grant"]["proposal_id"] == fresh["identifier"],
                "grant was not based on fresh proposal")
        if name == "expired_refresh":
            reject = receipt["old_id_rejected"]
            require(not reject["accepted"] and reject["stale_choice_rejected"], "old ID accepted")
            require(receipt["after_rejection"]["proposal"] == fresh, "old ID destroyed pending proposal")
            require(record["grant"]["basis"] == "agreed" and record["selected"] is None,
                    "agreement incorrectly retired a model")
        if name == "near_expiry_refresh":
            require("expire before its wire launch" in result["abort_reason"] and "launch_cycle" not in record,
                    "launch guard bypassed")
        else:
            require(record["launch_cycle"] >= fresh["cycle"], "response emitted before fresh choice")
    # Decode every edge in the saved hold, not just the interface's observation.
    states = [wire.state(initial["cycle"])] + [r for r in wire.transitions
               if initial["cycle"] < r["cycle"] <= end]
    require(all(r["resolved"] == 1 and r["target_enable"] == 2 for r in states),
            "response emitted during hold")
    # Opening the response is a host event at the pause cycle. The passive
    # transition recorder observes its annotation on the next simulated cycle;
    # the preceding pin sample still has the previous window's flag.
    require(all(r["awaiting_authorization"] for r in states if r["cycle"] > initial["cycle"]),
            "response window disappeared during hold")
    require(not any(initial["cycle"] <= e["cycle"] <= end and
                    e["event"] == "response_authorized" for e in trace["wire_events"]),
            "response authorized during hold")
    require(not any(initial["cycle"] < c <= end for c in wire.rises), "SCL rose during hold")
    require(not any(initial["cycle"] < e["cycle"] <= end for e in wire.events), "bus input inserted")
    for controller in trace["controller_events"]:
        for sample in controller:
            if sample["event"] in ("sample_ack", "sample_read") and "bit" in sample:
                require(wire.state(sample["cycle"], before_controller=True)["resolved"] & 1 == sample["bit"],
                        "native controller sample disagrees with pins")
    if final is not None:
        reads = [r for r in trace["driver_ipc"] if r["direction"] == "request" and
                 r["payload"]["op"] == "write_read"]
        require(len(reads) == final["read_attempts"], "native retry count disagrees")
        require(final["read_ret"] == (-5 if name == "permanent_refresh" else 0), "wrong native outcome")
        require(final["read_byte"] == (0x35 if name == "permanent_refresh" else 0xCA), "wrong native data")
        if name == "expired_refresh":
            require(final["read_attempts"] == 1 and final["sleep_calls"] == 0, "restarted request")
        require(result["pre_cleanup_pins"]["enable"] == 0, "target not released")
        packets = [p for p in wire.bytes if p["target_data"]]
        require([p["value"] for p in packets] == ([] if name == "permanent_refresh" else [0xCA]),
                "native outcome differs from decoded read data")
    return dict(case=name, status="passed", held_clocks=end-initial["cycle"],
                refreshes=len(events), driver_final=final, abort_reason=result["abort_reason"])


def exercise(parent, name):
    output = parent / name
    receipt = {}
    try:
        options = ["--arm", "generic" if name == "still_busy_refresh" else "semantic",
                   "--driver", "fixed", "--policy", "busy", "--hold", "disagreement",
                   "--timeout", "120", "--wait", "30"]
        if name == "permanent_refresh":
            options.append("--busy-forever")
        initial = invoke(output, "start", *options)
        require(initial["status"] == "paused", "session did not pause")
        receipt["initial"] = initial["observation"]
        old_id = initial["observation"]["proposal"]["identifier"]
        clocks = 1000 if name == "still_busy_refresh" else 40000
        if name == "near_expiry_refresh":
            busy = dict(initial["observation"]["states"])["busy"]
            clocks = busy["busy_until"] - initial["cycle"] - 128
        receipt["advanced"] = send(output, "advance", "--cycles", clocks)
        require(receipt["advanced"]["accepted"], "advance refused")
        if name != "legacy_stale":
            receipt["refreshed"] = send(output, "refresh", "--proposal-id", old_id)
            require(receipt["refreshed"]["accepted"], "refresh refused")
            fresh_id = receipt["refreshed"]["observation"]["proposal"]["identifier"]
            wait_state(output, lambda s: s.get("observation", {}).get("proposal", {}).get("identifier") == fresh_id)
            if name == "expired_refresh":
                receipt["old_id_rejected"] = send(output, "continue", "--proposal-id", old_id, "--select", "busy")
                receipt["after_rejection"] = send(output, "inspect")["observation"]
            old_id = fresh_id
        receipt["continuation"] = send(output, "continue", "--proposal-id", old_id, "--select", "busy")
        wait_state(output, lambda s: s["status"] in ("finished", "aborted"))
        invoke(output, "finish", "--wait", "30")
    finally:
        save(parent / (name + "-receipt.json"), receipt)
        # A failed test leaves its evidence; only this test's live container is cleaned up.
        if (output / "host-launch.json").exists() and not (output / "host-finish.json").exists():
            try:
                if (output / "state.json").exists() and read(output / "state.json")["status"] == "paused":
                    send(output, "abort", "--reason", "refresh acceptance test cleanup")
                invoke(output, "finish", "--wait", "30")
            except Exception as error:
                save(parent / (name + "-cleanup-error.json"), {"error": str(error)})
    return audit(name, read(output / "trace.json"), read(output / "result.json"), receipt)


def controls(output):
    base = read(output / "expired_refresh/trace.json")
    result = read(output / "expired_refresh/result.json")
    receipt = read(output / "expired_refresh-receipt.json")
    rejected = []
    for name in ("reused_id", "rewritten_initial", "retired_model", "inserted_scl"):
        trace = copy.deepcopy(base)
        event = next(e for e in trace["interaction_events"] if e["event"] == "proposal_refreshed")
        if name == "reused_id":
            event["observation"]["proposal"]["identifier"] = receipt["initial"]["proposal"]["identifier"]
        elif name == "rewritten_initial":
            next(e for e in trace["interaction_events"] if e["event"] == "paused")["observation"]["proposal"]["candidates"] = [["instant", 0], ["busy", 0]]
        elif name == "retired_model":
            event["retired_after"] = ["busy"]
        else:
            row = copy.deepcopy(Decoded(trace["transitions"]).state(receipt["initial"]["cycle"]))
            row.update(cycle=receipt["initial"]["cycle"] + 100, stage="rtl", target_enable=0,
                       controller_drive=3, resolved=3)
            trace["transitions"].append(row)
            trace["transitions"].sort(key=lambda r: (r["cycle"], r["stage"] == "controller"))
        try:
            audit("expired_refresh", trace, result, receipt)
        except (ValueError, KeyError, StopIteration) as error:
            rejected.append(dict(control=name, error=str(error)))
        else:
            raise ValueError("corrupted evidence accepted: " + name)
    return rejected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and output.name.startswith("eeprom-refresh-"),
            "use fresh build/eeprom-refresh-* output")
    output.mkdir(parents=True, exist_ok=False)
    inputs = {n: sha(ROOT/n) for n in SOURCES}
    report = dict(schema="held-response-refresh-v1", status="incomplete", source_sha256=inputs,
                  cases=[], comparator="Previous abort-only interface; not a competitor benchmark")
    save(output / "report.json", report)
    try:
        for name in CASES:
            report["cases"].append(exercise(output, name))
            save(output / "report.json", report)
            print(name + " passed", flush=True)
        report["corruptions_rejected"] = controls(output)
        require(inputs == {n: sha(ROOT/n) for n in SOURCES}, "sources changed during execution")
        report["status"] = "passed"
    except Exception as error:
        report.update(status="failed", error=str(error))
    report["artifacts"] = {str(p.relative_to(output)): sha(p) for p in output.rglob("*")
                            if p.is_file() and p.name != "report.json" and "sim_build" not in p.parts}
    save(output / "report.json", report)
    print(json.dumps(dict(status=report["status"], error=report.get("error"), output=str(output))), flush=True)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
