#!/usr/bin/env python3
"""Build a self-contained viewer of verified, recorded semantic-breakpoint runs."""

import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import sys
from urllib.parse import quote


CONTROL_OUTCOMES = {
    "late_switch_immediate": "completed",
    "late_switch_stop_commit": "completed",
    "watchdog_no_choice": "aborted",
    "host_stop_before_launch": "aborted",
    "reset_during_hold": "aborted",
    "early_response_rejected": "expected_rejection",
}
PERSONALITIES = ("immediate", "stop_commit")
POLARITIES = ("forward", "reverse")
DELAYS = (0, 128, 4096)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def expected_ids():
    primary = set()
    for polarity in POLARITIES:
        for personality in PERSONALITIES:
            for delay in DELAYS:
                primary.add("paired_%s_%s_%d" % (polarity, personality, delay))
            for boundary in ("restart", "stop"):
                primary.add("fixed_%s_%s_%s" % (polarity, personality, boundary))
        primary.add("paired_%s_stop" % polarity)
    return primary, primary | set(CONTROL_OUTCOMES)


def sole(events, name):
    matched = [event for event in events if event.get("event") == name]
    require(len(matched) == 1, "Expected exactly one " + name)
    return matched[0]


def decoded(case):
    return [(segment["bytes"], segment["acks"]) for segment in case["wire"]]


def load_record(report_path):
    raw_report = report_path.read_bytes()
    report = json.loads(raw_report)
    require(report.get("schema") == "protocol-semantic-breakpoint-v1", "Unsupported report schema")
    require(report.get("status") == "passed", "Report did not pass")
    for flag in ("sources_unchanged", "xml_passed", "exact_case_matrix_passed"):
        require(report.get(flag) is True, "Missing successful report check: " + flag)
    require(report.get("returncode") == 0 and report.get("timed_out") is False,
            "Simulation did not finish successfully")
    primary_ids, all_ids = expected_ids()
    rows = report.get("cases", [])
    require(len(rows) == 28 and {row.get("id") for row in rows} == all_ids,
            "Report must contain all 28 distinct frozen case identities")
    cases = {row["id"]: row for row in rows}
    require(report.get("observations", {}).get("cases") == rows,
            "Aggregate and original observation cases disagree")
    words = report.get("firmware", {}).get("words", [])
    require(0 < len(words) <= 64 and all(type(word) is int and 0 <= word <= 65535 for word in words),
            "Invalid downloadable firmware image")
    require(report.get("observations", {}).get("firmware") == report["firmware"],
            "Aggregate and observed firmware disagree")
    require(bool(report.get("source_revision")) and bool(report.get("source_sha256")),
            "Report lacks committed source provenance")
    traces = {}
    trace_paths = {}
    artifacts = report.get("artifacts", {})
    root = report_path.parent.resolve()
    for identity, case in cases.items():
        require(case.get("passed") is True, "Case did not pass: " + identity)
        expected_kind = "primary" if identity in primary_ids else "control"
        require(case.get("kind") == expected_kind, "Incorrect case kind: " + identity)
        outcome = "completed" if expected_kind == "primary" else CONTROL_OUTCOMES[identity]
        require(case.get("outcome") == outcome, "Incorrect case outcome: " + identity)
        if outcome == "expected_rejection":
            require(case.get("expected_rejection") is True and case.get("rejection_reasons"),
                    "Early-response control lacks its expected rejection")
        if identity.startswith("late_switch_"):
            require(bool(case.get("late_switch_rejection")), "Late selection was not refused")
        name = case.get("trace", "")
        relative = Path(name)
        require(name and not relative.is_absolute() and ".." not in relative.parts,
                "Unsafe or absent trace path")
        path = (root / relative).resolve()
        require(root in path.parents, "Trace escapes report directory")
        raw_trace = path.read_bytes()
        require(artifacts.get(name) == digest(raw_trace), "Trace hash mismatch: " + name)
        trace = json.loads(raw_trace)
        require(trace.get("case_id") == identity, "Trace identity mismatch: " + name)
        traces[identity], trace_paths[identity] = trace, path
    comparisons = report.get("observations", {}).get("comparisons", [])
    paired_ids = {identity for identity in primary_ids if identity.startswith("paired_")}
    require(len(comparisons) == 14 and {row.get("paired") for row in comparisons} == paired_ids,
            "Expected all 14 paired-versus-fixed comparisons")
    comparison_map = {row["paired"]: row for row in comparisons}
    views = []
    for case in rows:
        identity = case["id"]
        if identity not in paired_ids:
            continue
        require(case.get("controller_completed") is True and case.get("controller_reset_count") == 0,
                "Controller did not complete without reset: " + identity)
        require(case.get("released") is True, "Outputs were not released: " + identity)
        trace = traces[identity]
        require(not trace.get("wire_violations"), "Successful trace has wire violations")
        proposal = sole(trace["host_events"], "reply_proposal")
        selection = sole(trace["host_events"], "selection_committed")
        first = sole(trace["wire_events"], "first_response_bit")
        require(proposal["proposal"] == case["proposal"], "Reported proposal differs from trace")
        require(proposal["cycle"] <= selection["cycle"] < first["cycle"],
                "Choice did not precede first sampled reply bit")
        require(first.get("selected") is True, "First sampled reply bit was unselected")
        require(selection["personality"] == case["selected"] and
                selection["byte"] == case["selected_byte"], "Selection differs from case")
        require(first["bit"] == (case["selected_byte"] >> 7), "First bit differs from selected reply")
        baseline_id = "fixed_%s_%s_%s" % (case["polarity"], case["selected"], case["boundary"])
        comparison = comparison_map[identity]
        require(comparison.get("fixed") == baseline_id and comparison.get("equal") is True,
                "Recorded baseline comparison is absent or wrong")
        require(decoded(case) == decoded(cases[baseline_id]), "Decoded baseline mismatch")
        require(len(case["wire"]) == 2, "Expected two decoded address segments")
        write, read = case["wire"]
        require(write["bytes"] == [0xA4, case["written"]] and write["acks"] == [0, 0],
                "Unexpected decoded write transaction")
        require(read["bytes"] == [0xA5, case["selected_byte"]] and read["acks"] == [0, 1],
                "Unexpected decoded read transaction")
        require("stop_cycle" in read and ("stop_cycle" in write) == (case["boundary"] == "stop"),
                "Unexpected transaction boundaries")
        candidates = dict(case["proposal"]["candidates"])
        require(set(candidates) == set(PERSONALITIES), "Viewer requires both reply proposals")
        require(candidates[case["selected"]] == case["selected_byte"], "Reply contradicts proposal")
        views.append(dict(case=case, proposal=proposal, selection=selection, first=first,
                          baseline_id=baseline_id, candidates=candidates,
                          trace_path=trace_paths[identity]))
    return report, views, digest(raw_report)


def esc(value):
    return html.escape(str(value), quote=True)


def byte(value):
    return "0x%02X" % value


def link(path, output):
    return quote(os.path.relpath(str(path), str(output.parent)), safe="/")


def card(view, output):
    case = view["case"]
    immediate, stopped = (view["candidates"][name] for name in PERSONALITIES)
    proposal_cycle = view["proposal"]["cycle"]
    choice_cycle = view["selection"]["cycle"]
    first_cycle = view["first"]["cycle"]
    gap = first_cycle - choice_cycle
    is_stop = case["boundary"] == "stop"
    boundary_text = "STOP → START" if is_stop else "repeated START"
    explanation = ("The intervening bus STOP applied the pending write. Both interpretations now agree."
                   if is_stop else "The write changed the models’ state. Their first conflicting output is this read reply.")
    chosen_name = "Immediate write" if case["selected"] == "immediate" else "Commit on STOP"
    chips = [("START", "edge"), ("0xA4 · write address", "byte"), ("ACK", "ack"),
             (byte(case["wire"][0]["bytes"][1]), "byte"), ("ACK", "ack"),
             (boundary_text, "edge"), ("0xA5 · read address", "byte"), ("ACK", "ack"),
             (byte(case["wire"][1]["bytes"][1]), "reply"), ("NACK", "ack"), ("STOP", "edge")]
    flow = "".join('<span class="wire-chip %s">%s</span>' % (kind, esc(label)) for label, kind in chips)
    return '''<article class="record" id="record-%s" aria-label="Recorded case %s">
      <div class="record-heading"><span class="eyebrow">%s</span><span class="status">Completed</span></div>
      <h2>%s answers <span class="answer">%s</span></h2>
      <p class="explanation">%s</p>
      <div class="values">
        <div><span>Initial register</span><strong>%s</strong></div>
        <div><span>Controller writes</span><strong>%s</strong></div>
        <div><span>Selected reply</span><strong class="answer">%s</strong></div>
      </div>
      <div class="proposals">
        <div class="proposal %s"><span>Immediate write</span><strong>%s</strong><small>Apply data when written</small></div>
        <div class="proposal %s"><span>Commit on STOP</span><strong>%s</strong><small>Keep the old value until bus STOP</small></div>
      </div>
      <h3>Choice before the first sampled reply bit</h3>
      <div class="timeline">
        <div><span>Replies reported</span><strong>cycle %s</strong></div>
        <div><span>Choice committed</span><strong>cycle %s</strong></div>
        <div><span>First bit sampled</span><strong>cycle %s</strong></div>
      </div>
      <p class="timing-note">Selection preceded that bit by <b>%s clocks (%s µs)</b>. Extra scripted decision delay: <b>%s clocks (%s µs)</b>. One core clock is 50 ns.</p>
      <h3>Observed transaction · address 0x52</h3>
      <div class="wire-flow">%s</div>
      <p class="baseline"><span aria-hidden="true">✓</span> Same decoded bytes and ACKs as the ordinary fixed-personality run. The controller completed without reset.</p>
      <div class="evidence"><a href="%s">Raw pin and host trace ↗</a><span>Baseline: <code>%s</code></span></div>
      <details><summary>Recorded case identity</summary><code>%s</code><p>Absolute simulator cycles are shown above. Timing includes this run’s ordinary host handshakes; it is not a measured host or physical-device latency.</p></details>
    </article>''' % (
        esc(case["id"]), esc(case["id"]), "Agreement control" if is_stop else "First reply disagreement",
        chosen_name, byte(case["selected_byte"]), explanation, byte(case["initial"]), byte(case["written"]),
        byte(case["selected_byte"]), "chosen" if case["selected"] == "immediate" else "",
        byte(immediate), "chosen" if case["selected"] == "stop_commit" else "", byte(stopped),
        proposal_cycle, choice_cycle, first_cycle, gap, format(gap * 0.05, ".2f"),
        case["delay"], format(case["delay"] * 0.05, ".2f"), flow,
        esc(link(view["trace_path"], output)), esc(view["baseline_id"]), esc(case["id"]))


def option(group, identity, label, checked=False):
    return '<label class="option"><input type="radio" name="%s" id="%s"%s><span>%s</span></label>' % (
        group, identity, " checked" if checked else "", esc(label))


def render(report, views, report_hash, report_path, output):
    visibility = []
    for view in views:
        case = view["case"]
        selectors = ["#boundary-" + case["boundary"], "#polarity-" + case["polarity"]]
        if case["boundary"] == "restart":
            selectors.extend(("#choice-" + case["selected"], "#delay-" + str(case["delay"])))
        parent = ".viewer" + "".join(":has(%s:checked)" % value for value in selectors)
        visibility.append(parent + " #record-" + case["id"] + " { display:block; }")
    controls = '''<fieldset><legend>Write → read boundary</legend>%s%s</fieldset>
      <fieldset><legend>Register values</legend>%s%s</fieldset>
      <fieldset class="restart-options"><legend>Choose the reply interpretation</legend>%s%s</fieldset>
      <fieldset class="restart-options"><legend>Extra host decision delay</legend>%s%s%s</fieldset>
      <p class="stop-note">This recorded agreement control uses the immediate model and no extra delay. Both proposals are equal after STOP.</p>''' % (
        option("boundary", "boundary-restart", "Repeated START", True),
        option("boundary", "boundary-stop", "STOP before read"),
        option("polarity", "polarity-forward", "0x35 → 0xCA", True),
        option("polarity", "polarity-reverse", "0xCA → 0x35"),
        option("choice", "choice-immediate", "Immediate write", True),
        option("choice", "choice-stop_commit", "Commit on STOP"),
        option("delay", "delay-0", "0 clocks", True),
        option("delay", "delay-128", "128 clocks"),
        option("delay", "delay-4096", "4,096 clocks"))
    return '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Two interpretations, one transaction</title>
<style>
:root{color-scheme:light;--ink:#17312e;--muted:#596964;--paper:#f5f4ed;--line:#dbe2da;--green:#146557;--pale:#e8f4ed}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
.shell{max-width:1140px;margin:auto;padding:40px 26px 32px}header{max-width:850px;margin-bottom:28px}.eyebrow{font-size:11px;font-weight:750;letter-spacing:.12em;text-transform:uppercase;color:var(--green)}h1{font-size:clamp(30px,4.3vw,49px);line-height:1.1;letter-spacing:-.045em;margin:11px 0 16px;font-weight:680}header>p{font-size:18px;max-width:750px;color:var(--muted);margin:0 0 20px}.notice{padding:14px 17px;border-left:3px solid var(--green);background:#e8eee6;font-size:13px}.notice strong{display:block;color:var(--ink)}.summary{font-size:12px;color:var(--muted);margin-top:13px}
.viewer{display:grid;grid-template-columns:245px 1fr;gap:22px;align-items:start}.controls{padding:24px 20px;background:#ecede4;border:1px solid var(--line);border-radius:16px}.controls h2{font-size:17px;margin:0 0 22px}fieldset{border:0;padding:0;margin:0 0 23px;min-width:0}legend{font-size:12px;font-weight:700;margin-bottom:9px}.option{display:block;margin:6px 0;cursor:pointer}.option input{position:absolute;opacity:0;width:1px;height:1px}.option span{display:block;padding:9px 11px;font-size:13px;border:1px solid #d0d8cc;border-radius:8px;background:#f9faf5}.option input:checked+span{color:white;background:var(--green);border-color:var(--green);font-weight:650}.option input:focus-visible+span{outline:3px solid #a97822;outline-offset:3px}.stop-note{display:none;font-size:12px;color:var(--muted)}.viewer:has(#boundary-stop:checked) .restart-options{display:none}.viewer:has(#boundary-stop:checked) .stop-note{display:block}
.record{display:none;background:#fff;border:1px solid var(--line);border-radius:18px;padding:26px;box-shadow:0 6px 24px #24342b07}.record-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.status{font-size:11px;color:var(--green);border:1px solid #cee4d9;border-radius:30px;padding:4px 9px}.record h2{font-size:27px;line-height:1.2;letter-spacing:-.035em;margin:16px 0 9px}.answer{color:var(--green)}.explanation{font-size:14px;color:var(--muted);margin:0 0 20px}.values{display:grid;grid-template-columns:repeat(3,1fr);padding:16px 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line);gap:12px}.values span,.timeline span{display:block;font-size:11px;color:var(--muted)}.values strong{display:block;font:600 25px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace}.proposals{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:18px 0 25px}.proposal{border:1px solid var(--line);border-radius:10px;padding:13px 15px}.proposal.chosen{background:var(--pale);border-color:#9ec9b4}.proposal span{font-size:12px;font-weight:650}.proposal strong{display:block;font:600 25px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace}.proposal small{font-size:11px;color:var(--muted);display:block}h3{font-size:13px;margin:23px 0 12px}.timeline{display:grid;grid-template-columns:repeat(3,1fr);gap:9px}.timeline>div{position:relative;padding-top:13px;border-top:2px solid #9ab9ad}.timeline>div:before{content:"";width:7px;height:7px;border-radius:50%%;background:var(--green);position:absolute;top:-5px;left:0}.timeline strong{font-size:13px;font-weight:650}.timing-note{font-size:12px;color:var(--muted);margin:12px 0 24px}.timing-note b{font-weight:650;color:var(--ink)}.wire-flow{display:flex;flex-wrap:wrap;gap:5px}.wire-chip{padding:5px 7px;background:#f2f4ef;border-radius:5px;font-size:11px}.wire-chip.byte,.wire-chip.reply{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}.wire-chip.reply{background:var(--green);color:white;font-weight:700}.wire-chip.edge{color:#7b5e28;background:#f7f0df}.wire-chip.ack{color:var(--muted)}.baseline{font-size:12px;color:var(--green);padding:12px 0;border-bottom:1px solid var(--line);margin:14px 0}.baseline>span{font-weight:800;padding-right:3px}.evidence{display:flex;flex-wrap:wrap;gap:8px 18px;font-size:11px;color:var(--muted)}a{color:var(--green);text-underline-offset:3px}code{font-size:11px;overflow-wrap:anywhere}details{font-size:11px;color:var(--muted);margin-top:14px}summary{cursor:pointer}details>code{display:block;margin-top:8px}footer{margin-top:24px;padding-top:20px;border-top:1px solid var(--line);font-size:12px;color:var(--muted)}footer p{max-width:950px;margin:0 0 10px}.provenance{font-size:11px;overflow-wrap:anywhere}.no-has{display:none}@supports not selector(:has(*)){.record{display:block!important;margin-bottom:20px}.controls{display:none}.no-has{display:block}}
@media(max-width:760px){.shell{padding:24px 16px}.viewer{grid-template-columns:1fr}.controls{padding:18px;display:grid;grid-template-columns:1fr 1fr;gap:0 18px}.controls h2{grid-column:1/-1;margin-bottom:12px}fieldset{margin-bottom:12px}.record{padding:21px 18px}.record h2{font-size:24px}.stop-note{grid-column:1/-1}.timeline strong{font-size:12px}}
%s
</style></head><body><main class="shell">
<header><span class="eyebrow">Programmable protocol emulator · Recorded experiment</span>
<h1>Two interpretations.<br>One live transaction.</h1>
<p>The host compares two byte-register models, chooses a reply before its first bit reaches the controller, and lets that same transaction finish.</p>
<div class="notice"><strong>Recorded RTL simulation. Controls select separate recorded runs, not a live chip or human-speed demo.</strong>Change the controls to inspect preserved observations. No simulation runs in this page.</div>
<div class="summary">22 completed primary sessions · 6 controls behaved as expected · %s firmware words · 28 trace hashes verified</div></header>
<section class="viewer" aria-label="Explore recorded cases"><aside class="controls"><h2>Explore a recorded run</h2>%s</aside>
<div class="records"><p class="no-has">This browser shows all recorded cases because it does not support the CSS selection controls.</p>%s</div></section>
<footer><p>The fixed-personality baseline receives the same decoded bytes and ACKs. Different legal clock-stretch durations are expected. The models and peripheral behavior are deliberately constructed; this is a bounded digital workflow demonstration.</p>
<p>No physical interoperability, human response time, performance advantage, new hardware requirement or originality proof is established. Abort controls establish released outputs and an aborted session, not rollback or controller recovery.</p>
<p><a href="%s">Complete report and all 28 cases ↗</a></p>
<p class="provenance">Recorded source: <code>%s</code><br>Report SHA-256: <code>%s</code></p></footer>
</main></body></html>''' % ("\n".join(visibility), len(report["firmware"]["words"]), controls,
                           "".join(card(view, output) for view in views),
                           esc(link(report_path, output)), esc(report["source_revision"]), report_hash)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        report_path, output = args.report.resolve(), args.output.resolve()
        require(not output.exists(), "Refusing to overwrite an existing viewer")
        require(output.suffix.lower() == ".html", "Output must be an .html file")
        report, views, report_hash = load_record(report_path)
        page = render(report, views, report_hash, report_path, output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as stream:
            stream.write(page)
        print(json.dumps({"status": "created", "recorded_cases": 28,
                          "viewable_paired_cases": len(views), "output": str(output)}))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print("Cannot build recorded viewer: " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
