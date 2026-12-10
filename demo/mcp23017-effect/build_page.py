#!/usr/bin/env python3
"""Build an offline recorded-evidence viewer from a completed effect experiment.

Only reads data and historical source snapshots; never imports experiment code
or executes a simulation. Hash checks bind supplied files, not external trust.
"""

import argparse
import hashlib
import html
import json
import os
from pathlib import Path, PurePosixPath
from urllib.parse import quote


AUDITOR_SHA256 = "84f7dcc832153d00ca3c63513ae58dc7693b9523dc511540744fd1869e7040a4"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def member(root, name):
    """Artifact paths must remain inside the explicitly supplied directory."""
    relative = PurePosixPath(name)
    require(not relative.is_absolute() and ".." not in relative.parts,
            "Unsafe evidence path: " + str(name))
    path = root.joinpath(*relative.parts).resolve()
    require(path != root and root in path.parents, "Evidence escapes its directory")
    return path


def expected_specs():
    specs = []
    for driver in ("old", "fixed"):
        for selected in ("read_clears_irq", "nonclearing_mock"):
            for mode, delay in (("fixed", 0), ("paired", 0), ("paired", 500)):
                specs.append(dict(id=f"{driver}_{selected}_{mode}_{delay}", driver=driver,
                    selected=selected, mode=mode, delay=delay, dump="dump", event="event"))
    for driver in ("old", "fixed"):
        for control in ("no_dump", "no_event"):
            specs.append(dict(id=f"{driver}_{control}", driver=driver,
                selected="read_clears_irq", mode="paired", delay=0,
                dump="no_dump" if control == "no_dump" else "dump",
                event="no_event" if control == "no_event" else "event"))
    specs.append(dict(id="stale_effect_rejected", driver="old", selected="read_clears_irq",
        mode="paired", delay=500, dump="dump", event="event", control="stale"))
    return specs


def validate(experiment, audit_path):
    experiment, audit_path = experiment.resolve(), audit_path.resolve()
    report, audit = read(experiment / "report.json"), read(audit_path)
    require(report.get("schema") == "mcp23017-public-effect-v1" and report.get("status") == "passed",
            "A completed, passing MCP23017 report is required")
    rows = read(experiment / "observations.json")
    require(rows == report["cases"], "Report/observation mismatch")
    require([r["spec"] for r in rows] == expected_specs(), "Incomplete or different 17-case workload")
    plan = read(experiment / "plan.json")
    require(plan["cases"] == expected_specs() and digest(experiment / "plan.json") == report["plan_sha256"],
            "Frozen plan mismatch")
    require(report.get("comparative_advantage_established") is False, "Unsupported advantage claim")
    require(report["checks"] and all(c.get("passed") is True for c in report["checks"]),
            "Report contains missing or failed checks")
    require(report["firmware"]["word_count"] == len(report["firmware"]["words"]) == 63,
            "Expected the demonstrated 63-word program")
    required = {"observations.json", "plan.json", "source_hashes.json"}
    required.update(r["trace"] for r in rows)
    required.update("source/" + name for name in report["input_sha256"])
    require(required <= set(report["artifacts"]), "Missing evidence hash coverage")
    for name, expected in report["artifacts"].items():
        require(digest(member(experiment, name)) == expected, "Artifact hash mismatch: " + name)
    require(read(experiment / "source_hashes.json") == report["input_sha256"], "Input manifest mismatch")
    for name, expected in report["input_sha256"].items():
        require(digest(member(experiment, "source/" + name)) == expected,
                "Historical source snapshot mismatch: " + name)
    require(audit.get("schema") == "mcp23017-receipt-adversarial-audit-v1"
            and audit.get("status") == "passed" and audit.get("originals_unchanged") is True,
            "A passing receipt audit is required")
    require(audit["positive_checks"] and all(c.get("passed") is True for c in audit["positive_checks"]),
            "Receipt audit contains failed checks")
    require(len(audit["mutations"]) == 16 and len({m["name"] for m in audit["mutations"]}) == 16
            and all(m.get("rejected") is True for m in audit["mutations"]), "Expected 16 rejected mutations")
    require(audit["code_sha256"]["tools/audit_mcp23017_effect.py"] == AUDITOR_SHA256,
            "Unrecognized historical receipt auditor")
    require(audit["code_sha256"]["tools/check_mcp23017_effect.py"] ==
            report["input_sha256"]["tools/check_mcp23017_effect.py"], "Audit/checker source mismatch")
    # The audit records its original absolute paths. Remap that common root;
    # do not require the author's machine paths to exist in a reviewer bundle.
    originals = audit["original_sha256"]
    roots = [PurePosixPath(name).parent for name in originals if PurePosixPath(name).name == "report.json"]
    require(len(roots) == 1, "Ambiguous audit experiment root")
    bound = {}
    for name, expected in originals.items():
        try:
            relative = str(PurePosixPath(name).relative_to(roots[0]))
        except ValueError as error:
            raise ValueError("Audit binds an unrelated evidence directory") from error
        require(relative not in bound, "Duplicate audit binding")
        bound[relative] = expected
        require(digest(member(experiment, relative)) == expected, "Audit evidence mismatch: " + relative)
    require(set(bound) == {"report.json", "observations.json"} | {r["trace"] for r in rows},
            "Audit does not bind every case and summary")
    traces, latencies = {}, []
    for row in rows:
        spec, final = row["spec"], row["final"]
        trace = read(member(experiment, row["trace"]))
        traces[spec["id"]] = trace
        require(row["failure"] is None and not trace["wire_violations"], "Failed case or wire violation")
        require(trace["native_final"] == final, "Native result mismatch")
        if spec.get("control") == "stale":
            pending = trace["responses"][-1]
            require(row["expected_rejection"] is True and final is None and
                    "grant" not in pending and "launch_cycle" not in pending and
                    pending["data_divergent"] is False and not any(e["level"] for e in trace["irq_edges"]),
                    "Stale proposal was not refused before response launch")
            continue
        require(final is not None and not row["expected_rejection"], "Incomplete ordinary case")
        event = spec["event"] == "event"
        delivered = int(event and not (spec["driver"] == "old" and spec["dump"] == "dump"
                                      and spec["selected"] == "read_clears_irq"))
        require(final["delivered"] == delivered and final["irq_pending"] ==
                int(event and spec["selected"] == "nonclearing_mock"), "Application outcome mismatch")
        require(final["lock_held"] == [0, 0, 0] and final["lock_acquisitions"] == final["lock_releases"],
                "Unbalanced native locks")
        clears = [e for e in trace["effect_edges"] if e["effect"]["irq_before"] and not e["effect"]["irq_after"]]
        rises = [e for e in trace["irq_edges"] if e["level"] == 1]
        require(len(clears) == len(rises), "Unexpected physical IRQ transition")
        for edge, pin in zip(clears, rises):
            latency = pin["cycle"] - edge["cycle"]
            require(latency == 9, "Expected the recorded nine-cycle clear latency")
            latencies.append(latency)
        if spec["mode"] == "paired" and spec["dump"] == "dump" and event:
            divergent = [(i, r) for i, r in enumerate(trace["responses"]) if r["effect_divergent"]]
            require(len(divergent) == 1, "Expected one first effect disagreement")
            index, response = divergent[0]
            boundary = dict(register=16, byte_index=0, edge="falling", kind="last_data_bit")
            candidates = dict(response["proposal"]["candidates"])
            require(response["data_divergent"] is False and candidates == {
                "read_clears_irq": dict(response=1, irq_before=True, irq_after=False, consumed_event=1, boundary=boundary),
                "nonclearing_mock": dict(response=1, irq_before=True, irq_after=True, consumed_event=None, boundary=boundary)},
                "Same-byte interrupt-effect evidence mismatch")
            require(trace["transfers"][index // 2]["request"]["phase"] ==
                    ("dump" if spec["driver"] == "old" else "handler"), "Wrong application site")
            grant = response["grant"]
            require(grant["personality"] == spec["selected"] and
                    response["proposal"]["cycle"] <= grant["cycle"] < response["launch_cycle"],
                    "Selection did not precede response launch")
    require(len(latencies) == 8, "Missing clear timing measurements")
    return dict(report=report, audit=audit, rows=rows, traces=traces, latencies=latencies,
                experiment=experiment, audit_path=audit_path)


def render(data, output):
    esc = html.escape
    def link(path, text):
        href = quote(os.path.relpath(path, output.parent), safe="/.")
        return '<a href="' + esc(href, quote=True) + '">' + esc(text) + '</a>'
    traces, experiment = data["traces"], data["experiment"]
    report_link = link(experiment / "report.json", "Integration report")
    audit_link = link(data["audit_path"], "Adversarial audit")
    cases = []
    for row in data["rows"]:
        spec, final = row["spec"], row["final"]
        name = spec["id"]
        selected = "Device behavior" if spec["selected"] == "read_clears_irq" else "Incomplete mock"
        outcome = "Refused before launch" if final is None else f'{final["delivered"]} notification(s); IRQ ' + ("pending" if final["irq_pending"] else "clear")
        detail = json.dumps(dict(case=spec, native_result=final,
            first_effect_disagreement=next((r for r in traces[name]["responses"] if r["effect_divergent"]), None)), indent=2)
        cases.append(f'<tr><th scope="row">{esc(name)}</th><td>{esc(selected)}</td><td>{esc(outcome)}</td>'
                     f'<td>{link(experiment / row["trace"], "Trace JSON")}<details><summary>Recorded case</summary><pre>{esc(detail)}</pre></details></td></tr>')
    timelines = []
    for driver in ("old", "fixed"):
        name = f"{driver}_read_clears_irq_paired_500"
        trace = traces[name]
        response = next(r for r in trace["responses"] if r["effect_divergent"])
        grant = response["grant"]
        edge = next(e for e in trace["effect_edges"] if e["grant"]["identifier"] == grant["identifier"])
        physical = next(e for e in trace["irq_edges"] if e["level"] == 1 and e["cycle"] >= edge["cycle"])
        start = response["proposal"]["cycle"]
        events = [(start, "Same data, different effect", "Both candidates return 0x01. Only the device model consumes event 1."),
                  (grant["cycle"], "Selection authorized", "Choose the interrupt-clearing device behavior after a 500-cycle decision hold."),
                  (response["launch_cycle"], "Response launched", "The program streams the byte; the clear policy was already staged."),
                  (edge["cycle"], "Last data bit ends", "Eighth falling SCL edge: the selected model commits the interrupt effect."),
                  (physical["cycle"], "IRQ pin clears", "Nine core clocks later: 450 ns at 20 MHz, below the 600 ns bound.")]
        items = ''.join(f'<li><span class="time">+{cycle-start:,} clocks</span><div><strong>{esc(title)}</strong><p>{esc(body)}</p></div></li>' for cycle,title,body in events)
        caption = "Old driver: the diagnostic dump consumes the event" if driver == "old" else "Fixed driver: normal interrupt handling consumes the event"
        timelines.append(f'<details class="timeline" {"open" if driver == "old" else ""}><summary>{caption}</summary><ol>{items}</ol></details>')
    checks = len(data["report"]["checks"])
    document = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>When a diagnostic read consumes an interrupt</title>
<style>
:root{--ink:#172c3c;--muted:#516674;--paper:#f2f4ef;--card:#fff;--line:#d8e0dd;--teal:#006e68;--warm:#a64d21}*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 system-ui,sans-serif}main{max-width:1120px;margin:auto;padding:44px 28px 60px}a{color:var(--teal);text-underline-offset:3px}a:focus-visible,summary:focus-visible{outline:3px solid #c65d30;outline-offset:4px}.eyebrow{font-size:12px;font-weight:750;letter-spacing:.12em;text-transform:uppercase;color:var(--teal)}h1{font-size:clamp(34px,5.6vw,62px);letter-spacing:-.055em;line-height:1.06;max-width:850px;margin:14px 0 22px}h2{font-size:27px;letter-spacing:-.035em;margin:0 0 15px}h3{font-size:20px;margin:0 0 12px}.lead{max-width:800px;font-size:20px;color:var(--muted)}.badge{display:inline-block;padding:5px 12px;background:#dcece6;border-radius:50px;font-size:13px;font-weight:700}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:30px 0}.metric{background:var(--card);border:1px solid var(--line);padding:20px;border-radius:13px}.metric strong{display:block;font-size:32px;letter-spacing:-.04em}.metric span{color:var(--muted);font-size:14px}.panel{background:var(--card);border:1px solid var(--line);padding:27px;border-radius:16px;margin:20px 0}.twocol{display:grid;grid-template-columns:1fr 1fr;gap:18px}.device,.mock{padding:22px;border:1px solid var(--line);border-radius:12px}.device{border-top:4px solid var(--teal)}.mock{border-top:4px solid var(--warm)}.byte{font:700 34px ui-monospace,monospace;display:block;margin:10px 0}.muted{color:var(--muted)}.note{padding:16px 20px;background:#e7eee9;border-left:4px solid var(--teal);margin-top:20px}.warning{background:#fff5e9;border-left-color:var(--warm)}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:14px 10px;border-bottom:1px solid var(--line);vertical-align:top}thead th{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}tbody th{font-weight:600}.scroll{overflow:auto}.cases th{font:12px/1.6 ui-monospace,monospace;overflow-wrap:anywhere;max-width:260px}.cases td{font-size:14px}.cases details{margin-top:10px}summary{cursor:pointer;font-weight:650;padding:10px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-width:560px;font:12px/1.6 ui-monospace,monospace;background:#f3f6f4;padding:15px;border-radius:8px}.timeline{border-top:1px solid var(--line);margin-top:14px}.timeline ol{list-style:none;padding:0;margin:10px 0}.timeline li{display:grid;grid-template-columns:135px 1fr;gap:14px;padding:12px 0}.timeline p{margin:4px 0;color:var(--muted)}.time{font:12px ui-monospace,monospace;color:var(--teal);padding-top:6px}footer{font-size:13px;color:var(--muted);margin-top:28px}code{font-family:ui-monospace,monospace}.compact li{margin:8px 0}@media(max-width:700px){main{padding:28px 16px}.metrics{grid-template-columns:1fr 1fr}.twocol{grid-template-columns:1fr}.panel{padding:20px}.timeline li{grid-template-columns:100px 1fr}.lead{font-size:18px}}
</style></head><body><main><header><div class="eyebrow">Protocol emulator ASIC, recorded digital demonstration</div>
<h1>Same byte.<br>Different consequence.</h1><p class="lead">A diagnostic register read can erase the interrupt you are trying to inspect. Our breakpoint exposes that side effect before the chip emits the response.</p>
<span class="badge">Completed simulation, source-grounded Linux example</span></header>
<div class="metrics"><div class="metric"><strong>17</strong><span>completed cases, including refusal</span></div><div class="metric"><strong>63</strong><span>program words; RTL unchanged</span></div><div class="metric"><strong>450 ns</strong><span>observed IRQ-clear delay</span></div><div class="metric"><strong>16 / 16</strong><span>corrupted receipts rejected</span></div></div>
<section class="panel" aria-labelledby="problem"><h2 id="problem">The practical failure</h2><p>A historical Linux driver allowed its diagnostic dump to read the MCP23017 interrupt-capture register. That read clears a pending interrupt. Excluding the destructive register lets normal interrupt handling deliver the event.</p>
<div class="scroll"><table><thead><tr><th>Clearing device model</th><th>Diagnostic dump</th><th>Application result</th></tr></thead><tbody><tr><th scope="row">Old driver</th><td>Reads capture; IRQ is cleared</td><td><strong>0 notifications</strong>: event lost</td></tr><tr><th scope="row">Fixed driver</th><td>Skips capture; IRQ remains pending</td><td><strong>1 notification</strong>: legitimate service clears IRQ</td></tr></tbody></table></div><p class="muted">The published defect and its fix are prior work. This demonstration exercises a breakpoint on differing effects of an identical reply.</p></section>
<section class="panel" aria-labelledby="comparison"><h2 id="comparison">What a reply-only comparison misses</h2><div class="twocol"><div class="device"><h3>Device behavior</h3><span class="byte">0x01</span><p>Return the captured input, consume pending event 1, then deassert IRQ.</p></div><div class="mock"><h3>Incomplete observational mock</h3><span class="byte">0x01</span><p>Return the same captured input, preserve event 1, and leave IRQ asserted.</p></div></div><div class="note">The comparison includes the returned byte, IRQ transition, consumed event, and exact byte boundary. A stopped response can be continued with the selected interpretation.</div><div class="note warning">The nonclearing mock is deliberately inadequate. Choosing it is a counterfactual, not a faithful hardware repair: its IRQ remains pending after legitimate service.</div></section>
<section class="panel" aria-labelledby="timeline"><h2 id="timeline">Follow the recorded transaction</h2><p>These are recorded cycles from the paired cases with a 500-cycle (25 μs) decision hold. Opening a timeline does not run or alter the experiment.</p>''' + ''.join(timelines) + '''<p class="muted">The fixed driver's legitimate capture read also triggers an effect disagreement. The breakpoint exposes a consequence; it does not label every destructive read a bug.</p></section>
<section class="panel" aria-labelledby="limits"><h2 id="limits">What the evidence supports</h2><ul class="compact"><li>The original failure exists without an extra decision hold, and the added hold preserves its application result.</li><li>The firmware applies the selected IRQ effect 9 clocks after the last data bit's falling edge. At 20 MHz that is 450 ns, below the datasheet's 600 ns limit.</li><li>A new input event during a hold invalidates the old proposal even when its returned byte still agrees. The stale case refuses authorization before response launch.</li><li>Capable fixed-model callbacks produce the same application outcomes as paired selected continuations. No added diagnostic power or productivity has been established.</li></ul><div class="note warning">Native Linux source excerpts and explicit shims drive public RTL pins. This is not a full Linux kernel or physical chip test. Host-assisted framing and byte-boundary holds are instrumentation; the real MCP23017 does not drive SCL. Inputs remain stable during emitted bytes. The stale-case guarantee ends before cleanup STOP releases outputs.</div></section>
<section class="panel" aria-labelledby="evidence"><h2 id="evidence">Every case, including controls</h2><p>''' + str(checks) + ''' integration checks passed. The receipt audit independently checks file bindings and rejects targeted corruptions. Hash agreement establishes consistency, not external attestation.</p><ul>
  <li>''' + report_link + '''</li>
  <li>''' + audit_link + '''</li>
</ul><div class="scroll"><table class="cases"><thead><tr><th>Case</th><th>Interpretation</th><th>Recorded result</th><th>Evidence</th></tr></thead><tbody>''' + ''.join(cases) + '''</tbody></table></div></section>
<footer><p>Offline evidence viewer. All case data is embedded; evidence links point to files in the supplied bundle. No network requests or live simulation. Global originality and competition selection are not established.</p><p>Sources: Microchip DS20001952C §3.6.4, Figure 1-7 and Table 1-5; historical Linux precious-register fix b9b7fb29433b906635231d0a111224efa009198c. Full source, licenses, and input hashes are in the integration artifacts.</p></footer></main></body></html>'''
    return document.replace('<section class="panel" aria-labelledby="timeline">',
                            render_bench(data) + '<section class="panel" aria-labelledby="timeline">')


def render_bench(data):
    """Human-paced logical replay: positions are illustrative, states recorded."""
    episodes = []
    for name in ("old_read_clears_irq_paired_500", "fixed_read_clears_irq_paired_500",
                 "old_nonclearing_mock_paired_500", "stale_effect_rejected"):
        trace = data["traces"][name]
        response = next(r for r in trace["responses"] if r["effect_divergent"])
        start = response["proposal"]["cycle"]
        site = "The legitimate handler read" if name.startswith("fixed") else "The diagnostic read"
        events = [(start, "Breakpoint: same 0x01, different effect", site + " sees a pending event. The models disagree about its interrupt consequence.", "hold")]
        if name == "stale_effect_rejected":
            changes = [e for e in trace["model_history"] if e["cycle"] > start]
            for event in changes:
                events.append((event["cycle"], "A new input event arrives", "The returned capture byte still agrees, but the earlier proposal is stale.", "event"))
            events.append((changes[-1]["cycle"], "Old selection refused", "No grant and no response launch. The pending interrupt remains asserted.", "rejected"))
            title = "Stale selection: refuse before launch"
        else:
            grant = response["grant"]
            edge = next(e for e in trace["effect_edges"] if e["grant"]["identifier"] == grant["identifier"])
            final_cycle = next(e["cycle"] for e in trace["native_ipc"] if e["direction"] == "request" and e["payload"]["kind"] == "summary")
            preserves = "nonclearing_mock" in name
            events += [(grant["cycle"], "Preserving mock selected" if preserves else "Clear behavior selected",
                        "Counterfactual: preserve the interrupt using the inadequate mock." if preserves else "The host authorizes the device behavior; the chip has not emitted this byte yet.", "selected"),
                       (response["launch_cycle"], "Chip emits the response", "The 0x01 byte streams under the staged interrupt policy.", "stream"),
                       (edge["cycle"], "Last data bit ends", "The eighth falling SCL edge preserves the pending event." if preserves else "The eighth falling SCL edge commits the selected side effect.", "boundary")]
            if not preserves:
                irq = next(e for e in trace["irq_edges"] if e["level"] == 1 and e["cycle"] >= edge["cycle"])
                events.append((irq["cycle"], "IRQ deasserts after 450 ns", "Public pin observation: nine 20 MHz clocks after that byte boundary.", "clear"))
            conclusion = ("1 notification delivered, but IRQ remains pending after service. The mock is not a faithful repair."
                          if preserves else f'{trace["native_final"]["delivered"]} notification(s) delivered by the unchanged native handler excerpt.')
            events.append((final_cycle, "Application result", conclusion, "complete"))
            title = ("Incomplete mock: same byte, IRQ stays pending" if preserves else
                     "Old driver: diagnostic read loses event" if name.startswith("old") else "Fixed driver: handler delivers event")
        steps = []
        for cycle, title_step, description, state in events:
            pins = [r for r in trace["pin_changes"] if r["cycle"] <= cycle]
            require(bool(pins), "Missing recorded pin state for logical replay")
            steps.append(dict(cycle=cycle, relative=cycle-start, title=title_step, text=description,
                              state=state, irq=(pins[-1]["resolved"] >> 2) & 1,
                              notifications=trace["native_final"]["delivered"] if state == "complete" else None))
        episodes.append(dict(id=name, title=title, steps=steps))
    payload = json.dumps(episodes).replace("<", "\\u003c")
    return '''<style>
.bench-controls{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:18px 0}.bench-controls select{max-width:100%;min-height:42px;padding:8px;border:1px solid var(--line);border-radius:7px;background:white;color:var(--ink)}button{font:inherit;border:1px solid var(--teal);background:var(--teal);color:white;border-radius:8px;padding:9px 16px;cursor:pointer}button.secondary{background:white;color:var(--teal)}button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #c65d30;outline-offset:3px}.bench{background:#183d39;border-radius:15px;padding:15px 10px;overflow-x:auto;overscroll-behavior-x:contain}.bench svg{display:block;width:100%;min-width:640px;height:auto}.pan-cue{display:none}.bench .board{fill:#20544b;stroke:#5b8478;stroke-width:1.5}.bench .chip{fill:#132c30;stroke:#90b6aa;stroke-width:1.5}.bench .label{fill:#f2f7f1;font:600 18px system-ui}.bench .small{fill:#c1d5ce;font:13px system-ui}.bench .track{fill:none;stroke:#94bcaa;stroke-width:3}.bench .signal{fill:#dff596}.bench .led{fill:#eeb775;stroke:#fff;stroke-width:2}.bench .inactive{fill:#55776b}.bench .flow{opacity:0}.bench.playing.streaming .flow{opacity:1;animation:flow 1.6s ease-in-out infinite}.bench .selected{stroke:#dff596;stroke-width:3}.bench-info{display:grid;grid-template-columns:1fr auto;gap:18px;background:#f3f6f3;padding:18px;border-radius:10px;margin-top:14px}.bench-info p{margin:5px 0}.bench-counter{font:13px ui-monospace,monospace;color:var(--teal)}#bench-scrub{width:100%;margin:18px 0 3px;accent-color:var(--teal)}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}@keyframes flow{0%{transform:translateX(0)}100%{transform:translateX(-70px)}}@media(prefers-reduced-motion:reduce){.bench.playing.streaming .flow{animation:none}}@media(max-width:700px){.pan-cue{display:block;color:var(--muted);font-size:13px}}@media(max-width:600px){.bench-info{grid-template-columns:1fr}.bench .label{font-size:16px}.bench .small{font-size:12px}}
</style><section class="panel" aria-labelledby="bench-title"><div class="eyebrow">Logical bench, recorded states</div><h2 id="bench-title">Watch the proposed parts work together</h2>
<p>The drawing shows proposed hardware roles. The chip, controller, model host, and recorder are represented by the digital test harness here. Replay is paced for reading; the clock counts come from the trace.</p>
<div class="bench-controls"><label for="bench-case">Recorded case</label><select id="bench-case"></select><button id="bench-play" type="button">Play</button><button class="secondary" id="bench-step" type="button">Next step</button><button class="secondary" id="bench-reset" type="button">Reset</button></div>
<div class="bench" id="bench-board" tabindex="0" aria-label="Logical bench diagram; scroll horizontally on narrow screens"><svg viewBox="0 0 940 380" role="img" aria-labelledby="bench-svg-title bench-svg-desc"><title id="bench-svg-title">Proposed controller, FPGA emulator, model host and passive recorder</title><desc id="bench-svg-desc">An illustrative logical diagram, not electrical wiring. The replay highlights recorded control, response and interrupt states.</desc>
<rect class="board" x="20" y="100" width="240" height="180" rx="18"/><rect class="board" x="350" y="100" width="240" height="180" rx="18"/><rect class="board" x="680" y="100" width="240" height="180" rx="18"/>
<rect class="chip" x="70" y="145" width="140" height="80" rx="7"/><text class="label" x="140" y="180" text-anchor="middle">Controller</text><text class="small" x="140" y="202" text-anchor="middle">Driver requests</text>
<rect class="chip" id="bench-fpga" x="400" y="138" width="140" height="90" rx="7"/><text class="label" x="470" y="173" text-anchor="middle">FPGA</text><text class="small" x="470" y="198" text-anchor="middle">Our chip logic</text><text class="small" x="470" y="253" text-anchor="middle">63-word program</text>
<rect class="chip" id="bench-host" x="725" y="145" width="150" height="80" rx="7"/><text class="label" x="800" y="180" text-anchor="middle">Model host</text><text class="small" x="800" y="202" text-anchor="middle">Compare and choose</text>
<path class="track" d="M260 160H350M260 225H350M590 185H680M470 100V52H140V100"/><text class="small" x="305" y="147" text-anchor="middle">Reply</text><text class="small" x="305" y="250" text-anchor="middle">Requests</text><text class="small" x="635" y="167" text-anchor="middle">Policy</text><text class="small" x="305" y="38" text-anchor="middle">IRQ observation</text>
<circle id="bench-irq-led" class="led" cx="305" cy="52" r="10"/><circle class="signal flow" cx="340" cy="160" r="5"/>
<rect class="chip" x="350" y="310" width="240" height="52" rx="10"/><path class="track" d="M470 280V310"/><text class="label" x="470" y="343" text-anchor="middle">Passive recorder</text>
<circle class="inactive" cx="38" cy="118" r="5"/><circle class="inactive" cx="242" cy="262" r="5"/><circle class="inactive" cx="368" cy="118" r="5"/><circle class="inactive" cx="572" cy="262" r="5"/><circle class="inactive" cx="698" cy="118" r="5"/><circle class="inactive" cx="902" cy="262" r="5"/>
</svg></div><p class="pan-cue">Scroll the bench diagram sideways to inspect each role.</p><label class="sr-only" for="bench-scrub">Recorded step</label><input id="bench-scrub" type="range" min="0" max="5" value="0" step="1"><div class="bench-info" aria-live="polite" aria-atomic="true"><div><strong id="bench-state"></strong><p id="bench-description"></p><p id="bench-irq"></p></div><div class="bench-counter" id="bench-clock"></div></div>
<div class="note warning">This is a planned logical bench, not a tested wiring diagram. The current EEPROM board wrapper does not expose the extra IRQ and policy pins, and its host GPIO allocation is full. This MCP23017 hardware setup still needs a board/interface revision before building. No current bitstream or physical pin assignment is implied.</div><noscript><p>Interactive replay requires JavaScript. The static transaction timelines and all 17 evidence links below remain available.</p></noscript>
<script id="bench-data" type="application/json">''' + payload + '''</script><script>
(()=>{'use strict';const episodes=JSON.parse(document.getElementById('bench-data').textContent),el=id=>document.getElementById(id);let chosen=0,index=0,timer=null;
for(const [i,e] of episodes.entries()){const o=document.createElement('option');o.value=String(i);o.textContent=e.title;el('bench-case').append(o)}
function stop(){if(timer!==null){clearInterval(timer);timer=null}el('bench-play').textContent='Play';el('bench-board').classList.remove('playing')}
function draw(){const episode=episodes[chosen],s=episode.steps[index];el('bench-scrub').max=String(episode.steps.length-1);el('bench-scrub').value=String(index);el('bench-board').classList.toggle('streaming',s.state==='stream');el('bench-state').textContent=s.title;el('bench-description').textContent=s.text;el('bench-clock').textContent='Cycle '+s.cycle.toLocaleString()+', +'+s.relative.toLocaleString();el('bench-irq').textContent='Recorded IRQ: '+(s.irq?'clear (high)':'pending (low)')+(s.notifications===null?'':', Notifications: '+s.notifications);el('bench-irq-led').classList.toggle('inactive',Boolean(s.irq));el('bench-host').classList.toggle('selected',['hold','event','selected','rejected'].includes(s.state));el('bench-fpga').classList.toggle('selected',['stream','boundary','clear'].includes(s.state));el('bench-step').disabled=index===episode.steps.length-1}
el('bench-case').addEventListener('change',()=>{stop();chosen=Number(el('bench-case').value);index=0;draw()});el('bench-play').addEventListener('click',()=>{if(timer!==null){stop();return}if(index===episodes[chosen].steps.length-1)index=0;draw();el('bench-play').textContent='Pause';el('bench-board').classList.add('playing');timer=setInterval(()=>{index++;draw();if(index===episodes[chosen].steps.length-1)stop()},1700)});el('bench-step').addEventListener('click',()=>{stop();index=Math.min(index+1,episodes[chosen].steps.length-1);draw()});el('bench-reset').addEventListener('click',()=>{stop();index=0;draw()});el('bench-scrub').addEventListener('input',()=>{stop();index=Number(el('bench-scrub').value);draw()});draw();})();
</script></section>'''


def build(experiment, audit_path, output):
    output = output.resolve()
    require(not output.exists(), "Output already exists; choose a fresh HTML path")
    data = validate(experiment, audit_path)
    document = render(data, output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document)
    return dict(output=str(output), cases=len(data["rows"]), sha256=digest(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.experiment, args.audit, args.output)))
    except (ValueError, KeyError, OSError, TypeError) as error:
        parser.exit(1, "Cannot build MCP23017 viewer: " + str(error) + "\n")


if __name__ == "__main__":
    main()
