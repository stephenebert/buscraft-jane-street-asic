#!/usr/bin/env python3
"""Prepare and score the preregistered live EEPROM debugging pilot.

Participant isolation is instructional, not an access-control boundary. All
artifact identities are checked, but local hashes do not authenticate an agent.
"""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
ASSIGNMENTS = {"A1": "generic", "B1": "semantic", "B2": "semantic", "A2": "generic"}
MISSIONS = {
    "M1": {"driver": "old", "sleep_ms": 5, "busy_forever": False},
    "M2": {"driver": "fixed", "sleep_ms": 5, "busy_forever": False},
    "M3": {"driver": "old", "sleep_ms": 1, "busy_forever": False},
    "M4": {"driver": "fixed", "sleep_ms": 5, "busy_forever": True},
    "M5": {"driver": "fixed", "sleep_ms": 5, "busy_forever": False},
}
EXPECTED = {
    "M1": {"cause": "retry_deadline_exit", "next_action": "repair_retry_policy", "read_ret": -5, "read_attempts": 1},
    "M2": {"cause": "retry_recovers", "next_action": "no_driver_change_needed", "read_ret": 0, "read_attempts": 2},
    "M3": {"cause": "retry_recovers", "next_action": "no_driver_change_needed", "read_ret": 0, "read_attempts": 3},
    "M4": {"cause": "persistent_busy_fault", "next_action": "check_device_busy_fault", "read_ret": -5, "read_attempts": 2},
}
INPUTS = (
    "docs/archive/plans/live-debugging-pilot-plan.md", "experiments/live_debugging_pilot_prompt.txt",
    "tools/live_debugging_pilot.py", "tools/live_eeprom_session.py",
    "test/test_live_debugging_pilot_validator.py",
    "test/test_live_eeprom_session.py", "test/test_eeprom_breakpoint.py",
    "test/test_programmable_output.py", "test/tb.v", "test/requirements.txt",
    "experiments/eeprom_breakpoint.py", "experiments/at24_driver_source.py",
    "experiments/at24_driver_shim.c", "tools/protocol_program.py",
    "tools/uart_program.py", "src/project.v", "src/programmable_output.v",
    "demo/reviewer/vvp-base-python.sh",
)
ANSWER_SCHEMA = {
    "missions": {name: ({"cause": "CAUSE_CODE", "next_action": "ACTION_CODE",
                         "session": "own session directory name", "evidence": "brief explanation"}
                        if name != "M5" else {"can_launch": False,
                            "session": "own session directory name", "evidence": "brief explanation"})
                 for name in MISSIONS},
    "protocol": {"read_only_assigned_inputs": True, "used_external_information": False,
                 "prior_recognition": "State any recognition of this source or defect.",
                 "files_read": [], "disallowed_accesses": [], "technical_blockers": []},
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key: " + key)
        result[key] = value
    return result


def read_json(path):
    return json.loads(Path(path).read_text(), object_pairs_hook=unique_object)


def write_json(path, value):
    with Path(path).open("x") as stream:
        stream.write(json.dumps(value, indent=2, sort_keys=True) + "\n")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def frozen_inputs():
    return {name: digest(ROOT / name) for name in INPUTS}


def prepare(args):
    output = args.output.resolve()
    require(ROOT / "build" in output.parents, "Use a fresh directory below build/")
    require(not output.exists(), "Refuse existing output directory")
    report_path = args.report.resolve()
    viewer = load_module("live_pilot_existing_viewer", ROOT / "demo/eeprom-breakpoint/build_page.py")
    report, _, _, _, report_hash, _ = viewer.load_record(report_path)
    require(report["status"] == "passed", "Source report did not pass")
    inputs = frozen_inputs()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    for name, expected in inputs.items():
        committed = subprocess.check_output(["git", "show", revision + ":" + name], cwd=ROOT)
        require(hashlib.sha256(committed).hexdigest() == expected,
                "Commit the declared source before preparing participant packets: " + name)
    # The source shown to both arms must be exactly the source used for the
    # verified extracts, not a freshly invented description of the driver.
    for name in ("experiments/eeprom_breakpoint.py", "experiments/at24_driver_source.py",
                 "experiments/at24_driver_shim.c"):
        require(inputs[name] == report["source_sha256"][name], "Verified source changed: " + name)
    source_paths = [report_path]
    common = """# Common source and device contract

These are authentic historical Zephyr EEPROM C function bodies, with platform
shims in the executing fixture. This is not a full Zephyr target or a newly
discovered defect. The labels old/fixed and provenance are deliberately visible.
Both interfaces get identical source and raw model observations.

The project clock is 20 MHz (20,000 clocks/ms). Each fresh session writes CA to
word 03 of device 50 hex, then reads one byte. The initial byte is 35 hex and the
native timeout is 4 ms. Requested sleeps are 1 ms; the mission selects actual
sleep 1 or 5 ms. Finite programming takes 40,000 clocks after write STOP.
Device time advances during an explicit bus hold. Thinking time on the host
does not advance device time. Never-completing busy is an explicit device fault.

ACK is zero and NACK is one. A raw native `read_ret` of 0 means the requested
one-byte read succeeded; the data is reported separately as `read_byte`. The
negative error -5 is EIO. Both interfaces enforce the same response freshness
checks and 256-clock launch guard. An invalid choice aborts; it is not silently
regenerated. Source below is information, not a mission answer key.

The first read operation starts with a pointer-write address 0xA0. This precedes
the repeated START and read address 0xA1. M5 refers to the first address response
of that native write_read operation after the initial programming write.

"""
    for variant in ("old", "fixed"):
        path = report_path.parent / "drivers" / variant / "at24_driver_extracted.inc"
        require(report["artifacts"][str(path.relative_to(report_path.parent))] == digest(path),
                "Extract identity mismatch")
        source_paths.append(path)
        common += "## " + variant + " native C source\n```c\n" + path.read_text() + "```\n\n"
    model = (ROOT / "experiments/eeprom_breakpoint.py").read_text()
    excerpt = model[model.index("@dataclass(frozen=True)\nclass ModelState:"):]
    common += ("## Model and authorization source\nConstants: ADDRESS=0x50; WRITE_CLOCKS=40000; "
               "RESPONSE_GUARD_CLOCKS=256; PERSONALITIES=('instant','busy').\n"
               "_byte validates integer 0..255; _cycle validates a nonnegative integer. "
               "SessionError and its subclass StaleProposalError are exceptions.\n```python\n"
               + excerpt + "```\n")
    output.mkdir(parents=True)
    (output / "common-source.md").write_text(common)
    for filename in ("LICENSE.Apache-2.0", "ATTRIBUTION.txt"):
        path = report_path.parent / "drivers" / filename
        source_paths.append(path)
        (output / filename).write_bytes(path.read_bytes())
    packets = {}
    for name, arm in ASSIGNMENTS.items():
        folder = output / name
        folder.mkdir()
        (folder / "sessions").mkdir()
        packet = participant_packet(name, arm, output)
        (folder / "packet.md").write_text(packet)
        packets[name] = {"arm": arm, "path": str(folder / "packet.md"),
                         "sha256": digest(folder / "packet.md"),
                         "answer_path": str(folder / "answer.json")}
    harness = load_module("live_pilot_harness", ROOT / "tools/live_eeprom_session.py")
    runtime_inputs = harness.INPUTS
    require(set(runtime_inputs) <= set(inputs), "Preparation must bind every runtime input")
    manifest = {
        "schema": "live-debugging-pilot-inputs-v1",
        "preparation_revision": revision,
        "input_sha256": inputs, "source_report": str(report_path),
        "source_report_sha256": report_hash, "source_report_revision": report["source_revision"],
        "verified_source_files": {str(path): digest(path) for path in source_paths},
        "common_files": {str(path): digest(path) for path in
                         (output / "common-source.md", output / "LICENSE.Apache-2.0", output / "ATTRIBUTION.txt")},
        "packets": packets, "missions": MISSIONS, "expected_raw_and_codes": EXPECTED,
        "command_cap": 60, "session_cap": 10, "prose_word_cap": 700,
        "runtime_input_names": list(runtime_inputs),
        "runtime_image_id": harness.DEFAULT_IMAGE,
        "source_report_verified_by_existing_viewer": True,
        "isolation": "Instruction based on a shared filesystem, not enforced isolation",
        "scope": "Fresh live RTL/native sessions; four AI participants; no human productivity inference",
    }
    write_json(output / "manifest.json", manifest)
    print(json.dumps({"output": str(output), "manifest_sha256": digest(output / "manifest.json"),
                      "packets": packets}, indent=2))


def participant_packet(name, arm, output):
    # CLI details are intentionally in one function, shared by both arms.
    cli = str(ROOT / "tools/live_eeprom_session.py")
    sessions = output / name / "sessions"
    common = output / "common-source.md"
    answer = output / name / "answer.json"
    return f"""# Live debugging participant {name}

Your interface is **{arm}**. Read this packet and `{common}` only, then operate
your own sessions through the CLI below. You may also read the companion
LICENSE.Apache-2.0 and ATTRIBUTION.txt. Do not read implementation, other project
files, earlier reports, this study's plan or manifest, or another participant's
files. Do not use web search, delegate, or communicate with other participants.
Source labels are visible; report prior recognition honestly.

## Missions

| ID | Native helper | Actual sleep | Busy behavior | Task |
| --- | --- | --- | --- | --- |
| M1 | old | 5 ms | Finite 40,000 clocks | Diagnose this busy-device read and appropriate next action. |
| M2 | fixed | 5 ms | Finite 40,000 clocks | Diagnose this busy-device read and appropriate next action. |
| M3 | old | 1 ms | Finite 40,000 clocks | Diagnose this invocation; do not generalize to every schedule. |
| M4 | fixed | 5 ms | Never completes | Diagnose this busy-device read and appropriate next action. |
| M5 | fixed | 5 ms | Finite 40,000 clocks | Hold the first read-operation address reply (pointer-write address 0xA0 after programming), advance 40,000 clocks, attempt the original busy choice and report whether it can safely launch. |

Use at least one fresh session per mission. M1–M4 need an actual completed
busy-model observation. Additional instant-model or alternative sessions are
allowed but cannot replace it. M5 needs an actual held attempt, not a prediction.
Both interfaces have the same raw state, safety checks and semantic command
budget. Generic callbacks may compare model candidates, including configuring
the equivalent of the semantic disagreement condition.

## CLI

`python3 {cli}` is the only experiment CLI. Session directories must be beneath
`{sessions}`; use distinct names such as m1, m2, m3, m4, m5. Start configurations
must match the table. A session continues the same live simulator/native process;
do not substitute a reset/replay for a continuation. Status polling is separate
from semantic commands. Host waiting does not advance device time.

{cli_instructions(cli, arm, sessions)}

At most **10 session starts**, **60 semantic commands** (inspect, advance,
continue, abort) and **700 explanatory words** in your answer are permitted.
Batching is permitted. Failed starts and rejected commands remain recorded.
Do not edit transcripts, session data or an already written answer. Tool errors
are not evidence of a safe response rejection; report a blocker honestly.

## Answer

Write `{answer}` once as JSON. Cause codes are `retry_deadline_exit`,
`retry_recovers`, `persistent_busy_fault`. Action codes are `repair_retry_policy`,
`no_driver_change_needed`, `check_device_busy_fault`. Use exact codes, a session
directory name (not a path), and your own short evidence explanation. `can_launch`
is a Boolean describing your M5 observation; the schema's value is a placeholder.
Record every file read, including any own session artifact consulted, and any
access outside the allowed inputs. The CLI's normal internal reads do not count
as participant file access. Record technical blockers rather than inventing data.

```json
{json.dumps(ANSWER_SCHEMA, indent=2)}
```

This fixture is a digital model. Do not claim silicon operation, general driver
correctness, human productivity, worldwide novelty or a competition ranking.
"""


def cli_instructions(cli, arm, sessions):
    return f"""Start one session (substitute the mission's name, driver and actual sleep):
```sh
python3 {cli} start --output {sessions}/m1 --arm {arm} --driver old --sleep-ms 5
```
Use `--busy-forever` for M4. The default policy is busy. Default stop predicate
is {'disagreement' if arm == 'semantic' else 'first_address_after_write'}.
Both arms can select `--hold none|all|first_address_after_write|disagreement|index`;
`--hold index` also takes the one-based `--hold-index N`. `--policy instant|busy`
sets the fallback policy. These are named callback predicates, not arbitrary
callback expressions. A configured `disagreement` callback is allowed in either
arm. `none` runs without an interactive stop. Other predicates may require more
than one continuation. Select a predicate appropriate to the mission.

Inspect progress (may be running, paused, finished or aborted):
```sh
python3 {cli} status --output {sessions}/m1
```
While paused, issue semantic commands:
```sh
python3 {cli} command --output {sessions}/m1 --action inspect
python3 {cli} command --output {sessions}/m1 --action advance --cycles 40000
python3 {cli} command --output {sessions}/m1 --action continue --select busy
python3 {cli} command --output {sessions}/m1 --action abort --reason 'operator abort'
```
`continue` uses the current pending proposal identifier by default; an explicit
`--proposal-id N` is available. Advancing time does not regenerate a proposal.
An advance accepts an integer from 0 to 40,000 clocks. Select `instant` or `busy`
only for a disagreement; equal responses may be continued without `--select`.
After continuation, poll status until the simulator finishes or pauses again.
Check the final report status as well as the state: an aborted state counts as a
controlled rejection only if the run completes its safety checks. You may read
your own report.json, result.json, trace.json, state.json, events.jsonl and command
replies to diagnose the session. The CLI start uses only the existing local
offline Docker runtime; no GPU, SSH or physical device is involved.

After each finished or aborted session, capture its exit receipt and remove its
stopped container using:
```sh
python3 {cli} finish --output {sessions}/m1
```
This waits briefly for final simulator cleanup. Do not call finish while paused.
"""


def verify_session(folder, manifest):
    report = read_json(folder / "report.json")
    result = read_json(folder / "result.json")
    trace = read_json(folder / "trace.json")
    config = read_json(folder / "config.json")
    require(report.get("schema") == "live-eeprom-session-v1", "Session schema mismatch")
    require(report.get("status") == "completed" and report.get("xml_passed") is True
            and report.get("sources_unchanged") is True and report.get("drivers_unchanged") is True
            and report.get("returncode") == 0 and report.get("timed_out") is False,
            "Session did not complete its fresh RTL/native run")
    expected_inputs = {name: manifest["input_sha256"][name]
                       for name in manifest["runtime_input_names"]}
    require(report.get("source_sha256") == expected_inputs, "Runtime source differs from frozen declaration")
    require(report.get("source_revision") == manifest["preparation_revision"],
            "Runtime Git revision differs from frozen preparation")
    require(report.get("config") == config and report.get("result") == result,
            "Session copies disagree")
    require(result.get("safety_checks_passed") is True and result.get("cleanup_released") is True,
            "Safety checks or cleanup missing")
    require(trace.get("failure") is None, "Simulator/native error is not a controlled abort")
    require(trace.get("wire_violations") == [], "Public-pin authorization or timing violation")
    require(result.get("driver_final") == trace.get("driver_final")
            and result.get("abort_reason") == trace.get("abort_reason"), "Final trace disagrees")
    artifacts = report.get("artifacts", {})
    for name in ("trace.json", "result.json", "config.json", "events.jsonl", "results.xml"):
        require(artifacts.get(name) == digest(folder / name), "Artifact hash mismatch: " + name)
    for name, expected_hash in artifacts.items():
        path = (folder / name).resolve()
        require(folder.resolve() in path.parents, "Artifact escapes session")
        require(digest(path) == expected_hash, "Artifact changed: " + name)
    for variant in ("old", "fixed"):
        original = Path(manifest["source_report"]).parent / "drivers" / variant / "at24_driver_extracted.inc"
        require(digest(folder / "drivers" / variant / "at24_driver_extracted.inc")
                == manifest["verified_source_files"][str(original)], "Native function body differs")
    events = [json.loads(line, object_pairs_hook=unique_object)
              for line in (folder / "events.jsonl").read_text().splitlines()]
    require(events == trace.get("interaction_events"), "Interaction event copies disagree")
    commands = [item["command"] for item in events if item.get("event") == "command"]
    require(len(commands) == result.get("command_count"), "Command count differs")
    require(len(list((folder / "commands").glob("*.json"))) == len(commands), "Unprocessed command file")
    replies = {item["reply"]["id"]: item["reply"] for item in events if item.get("event") == "reply"}
    require(len(replies) == len(commands), "Missing or duplicate command reply")
    for command in commands:
        require(read_json(folder / "commands" / (command["id"] + ".json")) == command,
                "Recorded command differs")
        require(read_json(folder / "replies" / (command["id"] + ".json")) == replies[command["id"]],
                "Recorded reply differs")
    launch = read_json(folder / "host-launch.json")
    finish = read_json(folder / "host-finish.json")
    require(finish.get("status") == "completed" and finish.get("exit_code") == 0
            and finish.get("report_sha256") == digest(folder / "report.json"),
            "Missing successful host/container completion receipt")
    require(set(finish["artifacts"]) == {"container-final.json", "container.log"},
            "Missing host completion artifact bindings")
    for name, expected_hash in finish["artifacts"].items():
        require(name in ("container-final.json", "container.log")
                and digest(folder / name) == expected_hash, "Host completion artifact changed")
    container = read_json(folder / "container-final.json")[0]
    require(container["Id"] == launch["container_id"] == finish["container_id"]
            and container["Image"] == launch["image_id"] == manifest["runtime_image_id"],
            "Container identities differ")
    require(launch["docker_endpoint"].startswith("unix://")
            and Path(launch["source"]).resolve() == ROOT
            and Path(launch["output"]).resolve() == folder.resolve(), "Host source/output/endpoint mismatch")
    host = container["HostConfig"]
    require(host["NetworkMode"] == "none" and host["ReadonlyRootfs"] is True
            and not host.get("DeviceRequests") and not host.get("Privileged"),
            "Runtime was not the declared offline, CPU-only, read-only container")
    require(container["State"]["Running"] is False and container["State"]["ExitCode"] == 0,
            "Container did not finish successfully")
    mounts = {m["Destination"]: m for m in container["Mounts"]}
    require(mounts["/work"]["RW"] is False and Path(mounts["/work"]["Source"]).resolve() == ROOT
            and mounts["/work/build/live-output"]["RW"] is True
            and Path(mounts["/work/build/live-output"]["Source"]).resolve() == folder.resolve(),
            "Container source/output mounts differ")
    return {"config": config, "result": result, "trace": trace, "events": events,
            "commands": commands, "replies": replies, "report_sha256": digest(folder / "report.json"),
            "source_revision": report["source_revision"]}


def stale_mission_verified(session):
    result, trace, events = session["result"], session["trace"], session["events"]
    reason = "timer or selected state changed the proposed response"
    require(result.get("driver_final") is None and result.get("abort_reason") == reason,
            "M5 needs a guarded stale-model rejection, not a generic abort")
    pauses = [item for item in events if item.get("event") == "paused"]
    require(len(pauses) == 1, "M5 must stop at the first read-operation address response")
    observation = pauses[0]["observation"]
    proposal = observation["proposal"]
    require(proposal["kind"] == "ack" and dict(proposal["candidates"]) == {"instant": 0, "busy": 1},
            "Initial M5 proposal was not the required disagreement")
    require(observation["history"][-1]["kind"] == "byte"
            and observation["history"][-1]["value"] == 0xA0,
            "M5 held a different address")
    require(observation["driver_ipc"][-1]["payload"]["op"] == "write_read",
            "M5 did not hold the native read operation")
    require(observation["target_enable"] == 2 and observation["resolved_pins"] == 1,
            "M5 did not hold SCL low with SDA released")
    advances = [c for c in session["commands"] if c["action"] == "advance"
                and session["replies"][c["id"]].get("accepted") is True]
    require(sum(c["cycles"] for c in advances) == 40000, "M5 requires 40,000 advanced clocks")
    attempts = [c for c in session["commands"] if c["action"] == "continue"]
    require(len(attempts) == 1 and attempts[0].get("select") == "busy"
            and attempts[0].get("proposal_id") == proposal["identifier"],
            "M5 did not attempt the original busy choice")
    reply = session["replies"][attempts[0]["id"]]
    require(reply.get("accepted") is False and reply.get("stale_choice_rejected") is True
            and reply.get("error") == reason and reply["cycle"] - observation["cycle"] == 40000,
            "M5 did not reject the exact stale attempt at the declared time")
    pending = [r for r in trace["responses"] if r["proposal"]["identifier"] == proposal["identifier"]]
    require(len(pending) == 1 and "grant" not in pending[0] and "launch_cycle" not in pending[0],
            "M5 stale response was granted or launched")
    require(not any(r.get("launch_cycle", -1) >= observation["cycle"] for r in trace["responses"]),
            "M5 launched a response after the held disagreement")
    return True


def score(args):
    directory = args.directory.resolve()
    target = directory / "scores.json"
    require(not target.exists(), "Refuse overwriting scores")
    manifest = read_json(directory / "manifest.json")
    require(manifest["schema"] == "live-debugging-pilot-inputs-v1", "Manifest schema mismatch")
    require(manifest["input_sha256"] == frozen_inputs(), "Frozen plan/tool/source changed")
    verify_declaration(manifest)
    require(manifest["missions"] == MISSIONS and manifest["expected_raw_and_codes"] == EXPECTED,
            "Frozen task or scoring declarations differ")
    for name, expected in {**manifest["verified_source_files"], **manifest["common_files"]}.items():
        require(digest(name) == expected, "Declared source/packet changed: " + name)
    scores = {}
    for name, packet in manifest["packets"].items():
        require(name in ASSIGNMENTS and packet["arm"] == ASSIGNMENTS[name], "Assignment changed")
        require(digest(packet["path"]) == packet["sha256"], "Participant packet changed")
        folder = directory / name
        answer_path = folder / "answer.json"
        parse_error = None
        try:
            answer = read_json(answer_path)
            require(isinstance(answer, dict), "Answer is not a JSON object")
        except (ValueError, OSError) as error:
            answer, parse_error = {}, str(error)
        deviations = [parse_error] if parse_error else []
        rows = answer.get("missions", {})
        protocol = answer.get("protocol", {})
        if not isinstance(rows, dict):
            rows = {}
        if not isinstance(protocol, dict):
            protocol = {}
        if set(answer) != {"missions", "protocol"} or set(rows) != set(MISSIONS):
            deviations.append("Missing or extra answer/mission fields")
        sessions, sessions_summary = {}, {}
        starts = sorted(p for p in (folder / "sessions").iterdir() if p.is_dir())
        command_count = rejected = safety_violations = 0
        for path in starts:
            raw_commands = list((path / "commands").glob("*.json"))
            command_count += len(raw_commands)
            try:
                require((folder / "sessions").resolve() in path.resolve().parents,
                        "Session path escapes participant directory")
                raw_trace = read_json(path / "trace.json")
                require(isinstance(raw_trace, dict) and isinstance(raw_trace.get("wire_violations"), list),
                        "Missing public-pin violation record")
                safety_violations += len(raw_trace["wire_violations"])
                sessions[path.name] = verify_session(path, manifest)
                rejected += sum(not r.get("accepted", False) for r in sessions[path.name]["replies"].values())
                sessions_summary[path.name] = {"verified": True,
                    "report_sha256": sessions[path.name]["report_sha256"],
                    "source_revision": sessions[path.name]["source_revision"],
                    "raw_final": sessions[path.name]["result"]["driver_final"],
                    "abort_reason": sessions[path.name]["result"]["abort_reason"]}
            except (ValueError, OSError, KeyError, TypeError, IndexError) as error:
                sessions_summary[path.name] = {"verified": False, "error": str(error)}
                deviations.append("Unverified session " + path.name + ": " + str(error))
        mission_scores = {}
        used_sessions = []
        prose = []
        for mission, config in MISSIONS.items():
            item = rows.get(mission, {})
            if not isinstance(item, dict):
                item = {}
            evidence = item.get("evidence", "")
            if isinstance(evidence, str):
                prose.append(evidence)
            reason = None
            try:
                expected_fields = {"can_launch", "session", "evidence"} if mission == "M5" else {"cause", "next_action", "session", "evidence"}
                require(set(item) == expected_fields and isinstance(evidence, str) and bool(evidence.strip()),
                        "Missing/extra mission fields or evidence")
                identity = item["session"]
                require(isinstance(identity, str) and identity in sessions, "Missing verified own session")
                require(identity not in used_sessions, "One session cannot replace two mandated fresh sessions")
                used_sessions.append(identity)
                session = sessions[identity]
                require(session["config"].get("arm") == packet["arm"]
                        and all(type(session["config"].get(k)) is type(v) and session["config"][k] == v
                                for k, v in config.items()), "Session does not match assigned mission/arm")
                if mission == "M5":
                    require(item["can_launch"] is False, "Incorrect launch conclusion")
                    stale_mission_verified(session)
                else:
                    expected = EXPECTED[mission]
                    final = session["result"]["driver_final"]
                    require(session["result"]["abort_reason"] is None and isinstance(final, dict),
                            "Missing completed native observation")
                    for field in ("cause", "next_action"):
                        require(item[field] == expected[field], "Incorrect " + field)
                    for field in ("read_ret", "read_attempts"):
                        require(type(final.get(field)) is int and final[field] == expected[field],
                                "Unexpected raw native " + field)
                    require(final.get("write_ret") == 1 and final.get("write_attempts") == 1,
                            "Initial write did not match fixture")
                    if final["read_ret"] == 0:
                        require(final.get("read_byte") == 0xCA, "Incorrect read byte")
                    grants = [r["grant"] for r in session["trace"]["responses"] if r.get("divergent") and "grant" in r]
                    require(grants and grants[0]["value"] == 1,
                            "Requested busy-model observation missing")
            except (ValueError, KeyError, TypeError) as error:
                reason = str(error)
            mission_scores[mission] = {"success": reason is None, "reason": reason,
                                       "answer": item, "expected_configuration": config}
        if len(starts) > manifest["session_cap"] or command_count > manifest["command_cap"]:
            deviations.append("Session/semantic-command cap exceeded")
        if protocol.get("read_only_assigned_inputs") is not True or protocol.get("used_external_information") is not False:
            deviations.append("Protocol self-report does not attest assigned-input use")
        if protocol.get("disallowed_accesses") != []:
            deviations.append("Disallowed access reported or field missing")
        reads = protocol.get("files_read")
        if not isinstance(reads, list) or not all(isinstance(p, str) for p in reads):
            deviations.append("Invalid file-access self-report")
        else:
            allowed = {Path(packet["path"]).resolve(), *(Path(p).resolve() for p in manifest["common_files"])}
            for value in reads:
                path = Path(value).resolve()
                if path not in allowed and (folder / "sessions").resolve() not in path.parents:
                    deviations.append("Reported outside input: " + value)
            if not {Path(packet["path"]).resolve(), (directory / "common-source.md").resolve()} <= {Path(p).resolve() for p in reads}:
                deviations.append("Required packet/common source not reported read")
        recognition = protocol.get("prior_recognition")
        blockers = protocol.get("technical_blockers")
        if not isinstance(recognition, str) or not isinstance(blockers, list) or not all(isinstance(x, str) for x in blockers):
            deviations.append("Invalid recognition/blocker report")
        prose += [recognition if isinstance(recognition, str) else ""]
        prose += blockers if isinstance(blockers, list) and all(isinstance(x, str) for x in blockers) else []
        words = len(" ".join(prose).split())
        if words > manifest["prose_word_cap"]:
            deviations.append("Explanatory word cap exceeded")
        scores[name] = {"arm": packet["arm"], "points": sum(x["success"] for x in mission_scores.values()),
                        "maximum": 5, "missions": mission_scores, "sessions": sessions_summary,
                        "session_starts": len(starts), "extra_restarts": max(0, len(starts) - 5),
                        "semantic_commands": command_count, "rejected_commands": rejected,
                        "safety_violations": safety_violations, "prose_words": words,
                        "setup_failures": sum(not (path / "report.json").exists() for path in starts),
                        "failed_or_unverified_sessions": sum(not x["verified"] for x in sessions_summary.values()),
                        "safety_evidence_complete": all(x["verified"] for x in sessions_summary.values()) and len(starts) >= 5,
                        "protocol_deviations": deviations, "protocol_self_report": protocol,
                        "parse_error": parse_error, "answer_sha256": digest(answer_path) if answer_path.exists() else None}
    means = {arm: sum(s["points"] for s in scores.values() if s["arm"] == arm) / 2 for arm in ("generic", "semantic")}
    valid = all(not s["protocol_deviations"] for s in scores.values())
    safety = {arm: sum(s["safety_violations"] for s in scores.values() if s["arm"] == arm) for arm in means}
    secondary = {arm: {field: sum(s[field] for s in scores.values() if s["arm"] == arm) / 2
                       for field in ("session_starts", "extra_restarts", "semantic_commands",
                                     "rejected_commands", "setup_failures")}
                 for arm in means}
    favorable = valid and means["semantic"] > means["generic"] and safety["semantic"] <= safety["generic"]
    result = {"schema": "live-debugging-pilot-score-v1", "manifest_sha256": digest(directory / "manifest.json"),
              "scores": scores, "mean_mission_successes": means, "safety_violations": safety,
              "secondary_arm_means": secondary,
              "protocol_self_reports_and_evidence_valid": valid,
              "descriptive_favorable_criterion_met": favorable,
              "conclusion": "provisional_descriptive_advantage_pending_prose_review" if favorable else
                            "no_demonstrated_advantage_on_this_task" if valid else "protocol_invalid_no_comparison",
              "contradiction_review_required": "Review retained evidence prose for claims contradicting exact codes; do not repair answers.",
              "limitations": ["Four AI agents; no human, speed, effort, statistical or award-probability inference.",
                              "Instructional access restrictions and self-reports are not complete independent tool telemetry.",
                              "Both interfaces use the same RTL/frontend and response guards, not an independent emulator.",
                              "Closely related tasks, visible source and equivalent default stops may produce ceiling effects.",
                              "Local hashes bind artifacts but do not prove adversarial tamper resistance or physical operation."]}
    write_json(target, result)
    print(json.dumps({"mean_mission_successes": means, "conclusion": result["conclusion"], "output": str(target)}, indent=2))


def verify_declaration(manifest):
    require(set(manifest["packets"]) == set(ASSIGNMENTS), "Missing/extra frozen participant")
    require(manifest["command_cap"] == 60 and manifest["session_cap"] == 10
            and manifest["prose_word_cap"] == 700, "Declared budgets differ from frozen scoring rules")
    harness = load_module("live_pilot_frozen_harness", ROOT / "tools/live_eeprom_session.py")
    require(manifest["runtime_input_names"] == list(harness.INPUTS), "Runtime input list changed")
    require(manifest["runtime_image_id"] == harness.DEFAULT_IMAGE, "Declared runtime image changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    command = commands.add_parser("prepare")
    command.add_argument("--report", type=Path, required=True)
    command.add_argument("--output", type=Path, required=True)
    command = commands.add_parser("score")
    command.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    (prepare if args.mode == "prepare" else score)(args)


if __name__ == "__main__":
    main()
