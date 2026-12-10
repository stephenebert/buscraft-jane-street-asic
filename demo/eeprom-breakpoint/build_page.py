#!/usr/bin/env python3
"""Build a source-bound viewer of the eighteen recorded EEPROM driver cases."""

import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote


FIX_URL = "https://github.com/zephyrproject-rtos/zephyr/commit/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83"
DATASHEET_URL = "https://ww1.microchip.com/downloads/aemDocuments/documents/MPD/ProductDocuments/DataSheets/24AA00-24LC00-24C00-Data-Sheet-20001178J.pdf"
SOURCES = {
    "old": ("41279af8a416e45b26a08550a3fe882d4aabba5a",
            "c57280992cf90c786409770d64fb432e02a785e0acf6b4b4e709f969fda39197"),
    "fixed": ("62a13fb03b84ab618e6f2a26e36b90d2fcddfb83",
              "b71966010a9aec3865c13943a5b6f31d18fcbf1aaf46b193182cbcd97318da0f"),
}
CONTROL_OUTCOMES = {
    "normal_sleep_old": "completed", "normal_sleep_fixed": "completed",
    "stuck_busy_fixed": "driver_error", "ready_before_read_fixed": "completed",
    "early_ack_rejected": "expected_rejection", "stale_choice_rejected": "expected_rejection",
}
OUTCOME_FIELDS = ("write_ret", "read_ret", "read_byte", "write_attempts", "read_attempts", "sleep_calls")
FUNCTIONS = {"eeprom_at2x_limit_write_count", "eeprom_at24_write", "eeprom_at24_read"}
# Exact pairs keep historical evidence readable and reject unknown hardware.
RTL_IDENTITIES = {
    ("0219e0b86b9f9b606421147f8954c1590280523e5dc7bb503e81b0ba85f6d1d8",
     "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a"):
        {"id": "synchronous-reset-baseline", "label": "Synchronous-reset baseline, top 0219e0b86b9f"},
    ("d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
     "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a"):
        {"id": "reset-capture-v1", "label": "Reset capture v1, top d761b29cf37b"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rtl_identity(report):
    sources = report.get("source_sha256", {})
    pair = (sources.get("src/project.v"), sources.get("src/programmable_output.v"))
    require(pair in RTL_IDENTITIES, "Recorded RTL pair is not an approved viewer identity")
    return RTL_IDENTITIES[pair]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def expected_ids():
    primary, paired = set(), set()
    for version in ("old", "fixed"):
        for model in ("instant", "busy"):
            primary.add("fixed_%s_%s" % (version, model))
            for delay in (0, 4096):
                name = "paired_%s_%s_%d" % (version, model, delay)
                primary.add(name)
                paired.add(name)
    return primary, paired, primary | set(CONTROL_OUTCOMES)


def artifact(report, root, name):
    relative = Path(name)
    require(name and not relative.is_absolute() and ".." not in relative.parts,
            "Unsafe or missing artifact path")
    path = (root / relative).resolve()
    require(root in path.parents, "Artifact escapes report directory")
    data = path.read_bytes()
    require(report.get("artifacts", {}).get(name) == digest(data), "Artifact hash mismatch: " + name)
    return path, data


def wire_key(case):
    return [(item["bytes"], item["acks"]) for item in case["wire"]]


def validate_wire_events(case, trace):
    decoded, current = [], None
    for event in trace["wire_events"]:
        kind = event["event"]
        if kind == "start":
            current = dict(start_cycle=event["cycle"], bytes=[], acks=[], byte_cycles=[])
            decoded.append(current)
        elif kind == "byte":
            require(current is not None, "Recorded byte outside an address segment")
            current["bytes"].append(event["value"])
            current["acks"].append(event["ack"])
            current["byte_cycles"].append(event["cycle"])
        elif kind == "stop":
            require(current is not None, "Recorded STOP outside an address segment")
            current["stop_cycle"] = event["cycle"]
            current = None
    reported = [{key: value for key, value in item.items() if key != "trailing_boundary_bits"}
                for item in case["wire"]]
    require(decoded == reported, "Case summary disagrees with trace wire events: " + case["id"])


def validate_driver(case, trace):
    identity = case["id"]
    require(case["driver_final"] == trace["driver_final"], "Case and trace native result disagree")
    require(case["model_history"] == trace["model_history"], "Case and trace model histories disagree")
    require(case["responses"] == trace["responses"], "Case and trace response records disagree")
    require(trace.get("failure") is None, "Trace records an unexpected exception")
    final = trace["driver_final"]
    if case["outcome"] == "expected_rejection":
        require(final is None and case.get("expected_rejection") is True and case.get("rejection_reason"),
                "Rejected control invented a native completion or omitted its reason")
        if identity == "early_ack_rejected":
            require(any(item["reason"] == "target SDA driven before response authorization"
                        for item in trace["wire_violations"]), "Early ACK was not rejected by wire guard")
        else:
            require(not trace["wire_violations"], "Stale control released an unauthorized response")
        return
    require(trace.get("helper_returncode") == 0, "Native helper did not exit successfully")
    require(not trace["wire_violations"], "Successful/error-completed case has wire violations")
    finals = [item["payload"] for item in trace["driver_ipc"]
              if item["direction"] == "request" and item["payload"].get("op") == "final"]
    require(finals == [final], "Final result is not the one observed native IPC response")
    require(final["variant"] == case["driver"] and final["write_ret"] == 1 and final["read_called"],
            "Native invocation did not perform the expected source version/write/read")
    failed = case["outcome"] == "driver_error"
    require(final["read_ret"] == (-5 if failed else 0), "Unexpected native read return: " + identity)
    require(final["read_byte"] == (0x35 if failed else 0xCA), "Unexpected native receive buffer")
    reads = [item for item in case["transfers"] if item["request"]["op"] == "write_read"]
    require(final["write_attempts"] == 1 and final["read_attempts"] == len(reads),
            "Native attempt counts disagree with completed pin transfers")
    sleeps = [item for item in trace["driver_ipc"] if item["direction"] == "scheduler"]
    require(final["sleep_calls"] == len(sleeps), "Native sleep count disagrees with scheduler trace")
    require(all(item["requested_ms"] == 1 and item["actual_clocks"] == case["sleep_ms"] * 20000
                for item in sleeps), "Scheduler trace differs from declared modeled duration")
    require(case["controller_completed"] is True and case["controller_reset_count"] == 0
            and case["released"] is True, "Scenario did not complete and release without controller reset")
    require(case["minimum_sda_setup_clocks"] >= 6 and case["minimum_target_sda_hold_clocks"] >= 6,
            "Reported digital setup or target hold failed")
    if not failed:
        require(reads[-1]["sampled_read_bytes"] == [final["read_byte"]]
                and reads[-1]["result"] == 0, "Successful C data lacks corresponding pin readback")
    else:
        require(all(item["result"] == -5 and not item["sampled_read_bytes"] for item in reads),
                "Failed native read contradicts pin transactions")
    if case["kind"] == "primary":
        attempts = 2 if case["driver"] == "fixed" and case["selected"] == "busy" else 1
        require(final["read_attempts"] == attempts, "Primary attempt count differs from specified outcome")
        require(final["sleep_calls"] == int(case["selected"] == "busy"), "Primary sleep count mismatch")


def load_record(report_path):
    raw = report_path.read_bytes()
    report = json.loads(raw)
    root = report_path.parent.resolve()
    require(report.get("schema") == "protocol-eeprom-breakpoint-v1" and report.get("status") == "passed",
            "Require a completed, passed EEPROM report")
    for field in ("sources_unchanged", "drivers_unchanged", "xml_passed", "exact_case_matrix_passed",
                  "baseline_comparisons_passed"):
        require(report.get(field) is True, "Required report check is absent: " + field)
    require(report.get("returncode") == 0 and report.get("timed_out") is False,
            "Simulation did not finish successfully")
    require(re.fullmatch(r"[0-9a-f]{40}", report.get("source_revision", "")) is not None,
            "Missing committed source revision")
    require(report.get("source_sha256") and all(re.fullmatch(r"[0-9a-f]{64}", item)
                for item in report["source_sha256"].values()), "Invalid experiment source hashes")
    rtl_identity(report)
    manifest_path, manifest_bytes = artifact(report, root, "drivers/manifest.json")
    require(digest(manifest_bytes) == report["driver_manifest_sha256"], "Driver manifest digest mismatch")
    drivers = json.loads(manifest_bytes)
    require(drivers == report["drivers"] and drivers["protocol"] == "at24-stdio-v1",
            "Embedded and recorded native source manifests disagree")
    require(drivers["fix_url"] == FIX_URL and drivers["fix_commit"] == SOURCES["fixed"][0],
            "Incorrect upstream fix provenance")
    require(drivers["shim_sha256"] == report["source_sha256"]["experiments/at24_driver_shim.c"]
            and drivers["builder_sha256"] == report["source_sha256"]["experiments/at24_driver_source.py"],
            "Source adapter/shim provenance mismatch")
    for name, expected_hash in report["driver_artifacts_before"].items():
        unused, data = artifact(report, root, name)
        require(digest(data) == expected_hash, "Native input/output changed: " + name)
    for version, (commit, source_hash) in SOURCES.items():
        source = drivers["sources"][version]
        require(source["commit"] == commit and source["sha256"] == source_hash,
                "Wrong pinned upstream source: " + version)
        unused, data = artifact(report, root, "drivers/%s/eeprom_at2x.c" % version)
        require(digest(data) == source_hash, "Actual upstream source bytes do not match provenance")
        unused, data = artifact(report, root, "drivers/%s/at24-driver" % version)
        require(digest(data) == source["executable_sha256"], "Native executable differs from manifest")
        functions = source["extracted_functions"]
        require(len(functions) == 3 and {item["name"] for item in functions} == FUNCTIONS
                and all(item["body_modified"] is False for item in functions),
                "Expected three unchanged upstream functions")
    words = report.get("firmware", {}).get("words", [])
    require(0 < len(words) <= 64 and all(type(word) is int and 0 <= word <= 65535 for word in words),
            "Invalid downloadable firmware image")
    observed = report.get("observations", {})
    rows = report.get("cases", [])
    require(observed.get("status") == "passed" and observed.get("cases") == rows
            and observed.get("firmware") == report["firmware"], "Aggregate and simulator observations disagree")
    primary, paired, all_ids = expected_ids()
    require(len(rows) == 18 and {case.get("id") for case in rows} == all_ids,
            "Require all eighteen distinct predeclared cases")
    cases, traces, trace_paths = {}, {}, {}
    for case in rows:
        identity = case["id"]
        require(case.get("passed") is True, "Case did not pass: " + identity)
        require(case["kind"] == ("primary" if identity in primary else "control"), "Incorrect case kind")
        outcome = ("driver_error" if case["driver"] == "old" and case["selected"] == "busy"
                   else "completed") if identity in primary else CONTROL_OUTCOMES[identity]
        require(case["outcome"] == outcome, "Unexpected specified outcome: " + identity)
        path, data = artifact(report, root, case["trace"])
        trace = json.loads(data)
        require(trace["case_id"] == identity, "Trace identity differs from case")
        validate_wire_events(case, trace)
        validate_driver(case, trace)
        cases[identity], traces[identity], trace_paths[identity] = case, trace, path
    comparisons = report.get("comparisons", [])
    require(observed.get("comparisons") == comparisons and len(comparisons) == 8
            and {item.get("paired") for item in comparisons} == paired,
            "Require all eight paired-versus-fixed comparisons")
    views = []
    for comparison in comparisons:
        case = cases[comparison["paired"]]
        reference_id = "fixed_%s_%s" % (case["driver"], case["selected"])
        require(comparison["equal"] is True and comparison["fixed"] == reference_id,
                "Baseline comparison targets the wrong model/source")
        reference = cases[reference_id]
        require(wire_key(case) == wire_key(reference), "Paired wire events differ from ordinary fixed baseline")
        require(all(case["driver_final"][key] == reference["driver_final"][key] for key in OUTCOME_FIELDS),
                "Paired native result differs from ordinary fixed baseline")
        trace = traces[case["id"]]
        proposals = [item for item in trace["responses"] if item["divergent"]]
        require(len(proposals) == 1, "Paired run did not record exactly one first disagreement")
        first = proposals[0]
        require(first["proposal"] == case["first_reply_divergence"] and first["proposal"]["kind"] == "ack",
                "First disagreement is not the reported address ACK")
        require(dict(first["proposal"]["candidates"]) == {"instant": 0, "busy": 1},
                "Disagreement differs from instant ACK versus busy NACK")
        require(first["selected"] == case["selected"] == case["selected_model"], "Chosen model mismatch")
        second_address = case["wire"][1]
        require(second_address["bytes"][0] == 0xA0 and first["grant"]["value"] == second_address["acks"][0],
                "Chosen ACK/NACK differs from the sampled disputed response")
        ack_cycle = second_address["byte_cycles"][0]
        stop_cycle = case["wire"][0]["stop_cycle"]
        require(stop_cycle < first["cycle"] <= first["authorized_cycle"] <= first["launch_cycle"] < ack_cycle,
                "Selection was not committed before the disputed ACK was sampled")
        require(first["decision_delay"] == case["delay"], "Reported decision delay differs from case")
        finals = [item for item in trace["driver_ipc"] if item["direction"] == "request"
                  and item["payload"].get("op") == "final"]
        views.append(dict(case=case, first=first, stop_cycle=stop_cycle, ack_cycle=ack_cycle,
                          final_cycle=finals[0]["cycle"],
                          sleeps=[item for item in trace["driver_ipc"] if item["direction"] == "scheduler"],
                          baseline_id=reference_id, trace_path=trace_paths[case["id"]]))
    return report, views, cases, trace_paths, digest(raw), manifest_path


def esc(value):
    return html.escape(str(value), quote=True)


def link(path, output):
    return quote(os.path.relpath(str(path), str(output.parent)), safe="/")


def timing(cycle, case):
    return "%.4f ms" % ((cycle - case["begin_cycle"]) / 20000)


def event_row(title, cycle, case, note, emphasis=False):
    return '<li class="%s"><time>%s</time><div><strong>%s</strong><span>%s</span></div></li>' % (
        "key-event" if emphasis else "", timing(cycle, case), esc(title), esc(note))


def case_card(view, output):
    case, first, final = view["case"], view["first"], view["case"]["driver_final"]
    busy, old = case["selected"] == "busy", case["driver"] == "old"
    failed = final["read_ret"] != 0
    title = ("The old driver gives up before trying again." if failed else
             "The fixed driver retries and reads 0xCA." if busy else
             "The instant-ready mock lets this driver pass.")
    status = "Historical defect reproduced" if failed else "Read completed"
    explanation = ("The first read attempt is NACKed. Its requested 1 ms sleep takes 5 ms in this fixture. The old loop returns its previous error, although the modeled EEPROM is ready."
                   if failed else "After the same NACK and oversleep, the fixed loop makes another I2C attempt. Actual sampled reply bits fill its receive buffer."
                   if busy else "Immediate readiness avoids the retry path. Both source versions pass with this simplified mock, so it conceals this scheduling defect.")
    rows = [event_row("Byte write completes", view["stop_cycle"], case,
                      "Observed STOP starts the programming interval."),
            event_row("First response disagreement", first["cycle"], case,
                      "The next address proposes ACK for instant-ready; NACK for programming.", True),
            event_row("Scripted choice authorized", first["authorized_cycle"], case,
                      ("2 ms programming" if busy else "Instant-ready mock") +
                      "; the other model is retired."),
            event_row("Address reply sampled", view["ack_cycle"], case,
                      "NACK on resolved SDA." if busy else "ACK on resolved SDA.")]
    for sleep in view["sleeps"]:
        start = sleep["cycle"] - sleep["actual_clocks"]
        rows.append(event_row("Scheduler returns from sleep", sleep["cycle"], case,
                              "Requested %s ms at %s; recorded duration %.3f ms." % (
                                  sleep["requested_ms"], timing(start, case), sleep["actual_clocks"] / 20000)))
    rows.append(event_row("Native C helper returns", view["final_cycle"], case,
                          "Read returned -EIO (-5); no successful read byte." if failed else
                          "Read returned 0 with sampled byte 0x%02X." % final["read_byte"], True))
    gap = view["ack_cycle"] - first["authorized_cycle"]
    return '''<article class="case" id="case-%s" aria-label="Recorded case %s">
<div class="case-top"><span class="eyebrow">%s, %s</span><span class="badge %s">%s</span></div>
<h2>%s</h2><p class="explanation">%s</p>
<div class="stats"><div><span>C read return</span><strong>%s</strong></div><div><span>Read attempts</span><strong>%s</strong></div><div><span>Scheduler sleeps</span><strong>%s</strong></div></div>
<div class="choice"><div class="%s"><span>Instant-ready mock</span><b>ACK</b></div><div class="%s"><span>2 ms programming model</span><b>NACK</b></div></div>
<p class="selection-note">The chosen reply was authorized <b>%s clocks before its sampled ACK/NACK</b>. Added scripted decision wait: %s clocks (%.1f µs).</p>
<h3>What happened in this recorded run</h3><ol class="timeline">%s</ol>
<p class="baseline">Same bus transactions and C outcome as the ordinary fixed-model baseline. No controller restart.</p>
<div class="evidence"><a href="%s">Raw pin, model and native-C trace ↗</a><span>Baseline: <code>%s</code></span></div>
<details><summary>Case identity and timing scope</summary><code>%s</code><p>Times are measured from this recorded simulation’s start command, at 20 MHz. The host callbacks and scheduler advance simulated time. This is not physical-device or human decision latency.</p></details>
</article>''' % (esc(case["id"]), esc(case["id"]), "Before upstream fix" if old else "After upstream fix",
                  "busy selected" if busy else "instant selected", "error" if failed else "ok", status,
                  title, explanation, "−EIO" if failed else "0, success", final["read_attempts"], final["sleep_calls"],
                  "chosen" if not busy else "", "chosen" if busy else "", gap, case["delay"],
                  case["delay"] * 0.05, "".join(rows), esc(link(view["trace_path"], output)),
                  esc(view["baseline_id"]), esc(case["id"]))


def option(group, value, label, checked=False):
    return '<label class="option"><input type="radio" name="%s" id="%s-%s"%s><span>%s</span></label>' % (
        group, group, value, " checked" if checked else "", esc(label))


def render(report, views, cases, trace_paths, report_hash, manifest, report_path, output):
    visibility = []
    for view in views:
        case = view["case"]
        visibility.append(".viewer:has(#driver-%s:checked):has(#model-%s:checked):has(#delay-%s:checked) #case-%s {display:block}" % (
            case["driver"], case["selected"], case["delay"], case["id"]))
    controls = ("<fieldset><legend>Native driver source</legend>" +
                option("driver", "old", "Before fix", True) + option("driver", "fixed", "After fix") +
                "</fieldset><fieldset><legend>Selected device model</legend>" +
                option("model", "instant", "Instant-ready mock") + option("model", "busy", "2 ms programming", True) +
                "</fieldset><fieldset><legend>Extra decision wait</legend>" +
                option("delay", "0", "0 clocks", True) + option("delay", "4096", "4,096 clocks") + "</fieldset>")
    table_rows = []
    for model in ("instant", "busy"):
        cells = []
        for driver in ("old", "fixed"):
            final = cases["paired_%s_%s_0" % (driver, model)]["driver_final"]
            cells.append('<td class="%s"><strong>%s</strong><small>%s read attempt%s</small></td>' % (
                "failure" if final["read_ret"] else "success", "−EIO" if final["read_ret"] else "Reads 0x%02X" % final["read_byte"],
                final["read_attempts"], "" if final["read_attempts"] == 1 else "s"))
        table_rows.append("<tr><th>%s</th>%s</tr>" % ("Instant-ready mock" if model == "instant" else "2 ms programming", "".join(cells)))
    names = {
        "normal_sleep_old": "Normal 1 ms sleep, old source", "normal_sleep_fixed": "Normal 1 ms sleep, fixed source",
        "stuck_busy_fixed": "Never-ready fault, fixed source", "ready_before_read_fixed": "Ready before read, agreement",
        "early_ack_rejected": "Deliberately early ACK", "stale_choice_rejected": "Choice held until busy reply is stale",
    }
    control_rows = []
    for identity in CONTROL_OUTCOMES:
        case = cases[identity]
        if case["outcome"] == "expected_rejection":
            result = "Rejected as intended"
        elif case["driver_final"]["read_ret"]:
            result = "Returned error after %d attempts" % case["driver_final"]["read_attempts"]
        else:
            result = "Read 0x%02X in %d attempt%s" % (case["driver_final"]["read_byte"],
                     case["driver_final"]["read_attempts"], "" if case["driver_final"]["read_attempts"] == 1 else "s")
        control_rows.append('<tr><td><a href="%s">%s</a></td><td>%s</td></tr>' % (
            esc(link(trace_paths[identity], output)), names[identity], result))
    return '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>A real driver bug, exposed at the first disagreement</title><style>
:root{color-scheme:light;--ink:#243b44;--muted:#61727b;--paper:#f5f6f4;--line:#dce4e3;--blue:#246375;--pale:#e8f3f4;--red:#9b4430;--warm:#fff0e8}*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}.shell{max-width:1120px;padding:40px 24px 30px;margin:auto}.eyebrow{font-size:10px;font-weight:750;text-transform:uppercase;letter-spacing:.13em;color:var(--blue)}header{max-width:880px}h1{font-size:clamp(34px,4.5vw,52px);line-height:1.08;letter-spacing:-.043em;margin:12px 0 18px;font-weight:680}header>p{font-size:18px;color:var(--muted);max-width:810px;margin:0 0 18px}.notice{font-size:12px;border-left:3px solid var(--blue);padding:12px 16px;background:#e9efef}.notice strong{display:block}.proof{margin-top:13px;font-size:11px;color:var(--muted)}a{color:var(--blue);text-underline-offset:3px}.comparison{background:white;border:1px solid var(--line);border-radius:14px;padding:18px 22px;margin:26px 0}.comparison h2{font-size:17px;margin:0 0 4px}.comparison p{font-size:12px;color:var(--muted);margin:0 0 12px}table{border-collapse:collapse;width:100%%;font-size:13px;text-align:left}th,td{padding:10px 12px;border-bottom:1px solid var(--line)}thead th{font-size:11px;color:var(--muted);font-weight:650}tbody tr:last-child>*{border-bottom:0}tbody th{font-weight:600;width:40%%}.comparison td{width:30%%}.comparison td strong,.comparison td small{display:block}.comparison td small{font-size:10px;color:var(--muted);margin-top:2px}.success strong{color:var(--blue)}.failure{background:var(--warm)}.failure strong{color:var(--red)}
.viewer{display:grid;grid-template-columns:218px 1fr;gap:20px;align-items:start}.controls{padding:21px 17px;border:1px solid var(--line);border-radius:14px;background:#edf1ef}.controls h2{font-size:15px;margin:0 0 18px}fieldset{padding:0;margin:0 0 19px;border:0;min-width:0}fieldset:last-of-type{margin-bottom:0}legend{font-size:11px;font-weight:700;margin-bottom:7px}.option{display:block;margin:6px 0;cursor:pointer}.option input{position:absolute;opacity:0;width:1px;height:1px}.option span{display:block;padding:9px 11px;border:1px solid #cfdbd8;border-radius:7px;background:#fbfcfa;font-size:12px}.option input:checked+span{background:var(--blue);border-color:var(--blue);color:white;font-weight:650}.option input:focus-visible+span{outline:3px solid #b17421;outline-offset:3px}.controls>p{font-size:11px;color:var(--muted);margin:17px 0 0}.case{display:none;padding:25px;background:#fff;border:1px solid var(--line);border-radius:16px;box-shadow:0 4px 24px #223b3b05}.case-top{display:flex;flex-wrap:wrap;gap:8px;justify-content:space-between;align-items:center}.badge{font-size:10px;border-radius:25px;padding:4px 9px;background:var(--pale);color:var(--blue)}.badge.error{background:var(--warm);color:var(--red)}.case h2{font-size:26px;line-height:1.18;letter-spacing:-.025em;margin:17px 0 10px;max-width:650px}.explanation{color:var(--muted);font-size:13px;margin:0 0 18px}.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:13px 0}.stats span{font-size:10px;color:var(--muted);display:block}.stats strong{display:block;font-size:22px;font-weight:650;margin-top:3px}.choice{display:grid;grid-template-columns:1fr 1fr;gap:11px;margin-top:18px}.choice>div{padding:12px 14px;border:1px solid var(--line);border-radius:9px}.choice span{display:block;font-size:11px;color:var(--muted)}.choice b{font:600 23px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace}.choice .chosen{border-color:#81b2bd;background:var(--pale)}.choice .chosen span{color:var(--blue)}.selection-note{font-size:11px;color:var(--muted);margin:11px 0 20px}.selection-note b{color:var(--ink);font-weight:600}h3{font-size:13px;margin:19px 0 13px}.timeline{list-style:none;padding:0;margin:0}.timeline li{display:grid;grid-template-columns:95px 1fr;gap:15px;padding:0 0 17px;position:relative}.timeline li:last-child{padding-bottom:0}.timeline time{font:11px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;color:var(--muted);padding-top:2px;text-align:right}.timeline li>div{padding-left:18px;position:relative}.timeline li>div:before{content:"";position:absolute;left:0;top:6px;width:6px;height:6px;border-radius:50%%;background:#91afb3}.timeline li:not(:last-child)>div:after{content:"";position:absolute;left:2.5px;top:15px;bottom:-14px;width:1px;background:var(--line)}.timeline strong{font-size:12px;display:block;font-weight:650}.timeline span{display:block;font-size:11px;color:var(--muted);margin-top:2px}.timeline .key-event strong{color:var(--blue)}.timeline .key-event>div:before{background:var(--blue)}.baseline{margin:20px 0 12px;padding-top:14px;border-top:1px solid var(--line);font-size:11px;color:var(--blue)}.evidence{display:flex;gap:6px 18px;flex-wrap:wrap;font-size:10px;color:var(--muted)}code{font-size:10px;overflow-wrap:anywhere}details{font-size:11px;color:var(--muted);margin-top:15px}summary{cursor:pointer;font-weight:600}details>code{display:block;margin-top:7px}.control-results{margin-top:23px;padding:18px 21px;background:#fff;border:1px solid var(--line);border-radius:12px}.control-results summary{font-size:13px;color:var(--ink)}.control-results table{margin-top:12px;font-size:11px}.control-results td{padding:9px 0}.control-results td:last-child{text-align:right;padding-left:15px;color:var(--muted)}footer{padding-top:24px;margin-top:25px;border-top:1px solid var(--line);font-size:12px;color:var(--muted)}footer p{max-width:980px;margin:0 0 10px}.provenance{font-size:10px;overflow-wrap:anywhere}.no-has{display:none}@supports not selector(:has(*)){.case{display:block!important;margin-bottom:20px}.controls{display:none}.no-has{display:block}}
@media(max-width:740px){.shell{padding:25px 16px}.viewer{grid-template-columns:1fr}.controls{display:grid;grid-template-columns:1fr 1fr;gap:0 16px;padding:17px}.controls h2,.controls>p{grid-column:1/-1}.controls h2{margin-bottom:10px}.controls>p{margin-top:0}fieldset{margin-bottom:12px}.case{padding:20px 17px}.case h2{font-size:23px}.comparison{padding:15px 13px}th,td{padding:9px 7px}.timeline li{grid-template-columns:83px 1fr;gap:8px}.stats strong{font-size:19px}}
%s</style></head><body><main class="shell"><header><span class="eyebrow">Programmable protocol emulator, Source-grounded debugging</span>
<h1>A real driver bug,<br>hidden by an instant-ready mock.</h1>
<p>Two EEPROM models follow the same write. The emulator holds their first disputed ACK, then continues authentic Zephyr driver code with the selected behavior.</p>
<div class="notice"><strong>Recorded native-C + RTL experiment. These controls select saved runs.</strong>No live chip, new simulation or human-speed decision is running in this page.</div>
<div class="proof">18 planned cases verified, 8 paired/fixed comparisons, %s firmware words, %s</div></header>
<section class="comparison" aria-label="Model assumption comparison"><h2>The assumption that hides the defect</h2><p>After a byte write, the modeled 1 ms driver sleep can take 5 ms. Read outcomes below come from the recorded C returns.</p>
<table><thead><tr><th>Device behavior</th><th>Before fix</th><th>After fix</th></tr></thead><tbody>%s</tbody></table></section>
<section class="viewer" aria-label="Select a recorded experiment"><aside class="controls"><h2>Select a recorded case</h2>%s<p>The choice was scripted during simulation. Each setting opens a separately recorded run.</p></aside><div class="records"><p class="no-has">This browser shows every recorded case because CSS selection controls are unsupported.</p>%s</div></section>
<details class="control-results"><summary>Six controls: ordinary scheduling, agreement and deliberate faults</summary><table><tbody>%s</tbody></table><p>Expected rejection ends that scenario and stops its native helper. It is not a successful driver return.</p></details>
<footer><p><strong>Why this matters.</strong> The <a href="%s">published Zephyr fix</a> addresses a sleep overshooting the retry deadline. Here, a simplistic mock bypasses the affected path. The breakpoint identifies the first device response where that assumption matters and preserves the selected continuation.</p>
<p>The <a href="%s">Microchip EEPROM specification</a> defines programming after STOP and NACK while busy. The 2 ms programming interval and 5 ms scheduled sleep are explicit modeled conditions. We execute three unchanged extracted C functions with platform shims and the actual RTL; this is not full Zephyr, a target-CPU simulation or a physical board measurement.</p>
<p>Ordinary fixed-model runs reproduce the same defect. This demonstrates a debugging interaction, not extra detection power, measured productivity, first invention or competition selection.</p>
<ul>
  <li><a href="%s">All 18 cases and artifact hashes ↗</a></li>
  <li><a href="%s">Native source and attribution manifest ↗</a></li>
</ul>
<p class="provenance">Frozen experiment source: <code>%s</code><br>Top RTL SHA-256: <code>%s</code><br>Core RTL SHA-256: <code>%s</code><br>Report SHA-256: <code>%s</code></p></footer></main></body></html>''' % (
        "\n".join(visibility), len(report["firmware"]["words"]), esc(rtl_identity(report)["label"]), "".join(table_rows), controls,
        "".join(case_card(view, output) for view in views), "".join(control_rows), FIX_URL, DATASHEET_URL,
        esc(link(report_path, output)), esc(link(manifest, output)), esc(report["source_revision"]),
        esc(report["source_sha256"]["src/project.v"]), esc(report["source_sha256"]["src/programmable_output.v"]), report_hash)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report_path, output = args.report.resolve(), args.output.resolve()
        require(output.suffix.lower() == ".html" and not output.exists(), "Use a new .html output filename")
        report, views, cases, paths, report_hash, manifest = load_record(report_path)
        page = render(report, views, cases, paths, report_hash, manifest, report_path, output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as stream:
            stream.write(page)
        print(json.dumps(dict(status="created", cases=18, selectable_cases=len(views), output=str(output))))
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        print("Cannot build recorded EEPROM viewer: " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
