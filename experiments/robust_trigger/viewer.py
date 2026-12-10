#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate a recorded, evidence-bound 84-case reviewer view; never simulate.

API: generate(output: Path) -> receipt. The populated native-run directory must
contain audit.json and the original audited artifacts/source notices. Writes
index.html and viewer.json exclusively, refusing any existing output file.
"""
import argparse
import hashlib
import html
import json
from pathlib import Path

PREFIXES = {
    "none": "No preceding traffic",
    "other_address": "Another device address",
    "other_register": "Another register",
    "address_nack": "Address not acknowledged",
    "pointer_nack": "Pointer not acknowledged",
    "partial_stop": "STOP before the pointer",
    "restart_other_address": "Repeated START to another address",
}
VARIANTS = {"old": "Original handler", "race_fix": "Intermediate repair",
            "complete_fix": "Complete upstream repair"}
EXPECTED = {"old": (0, 0, 0, 1, 5), "race_fix": (0, 1, 1, 1, 1),
            "complete_fix": (1, 0, 0, 2, 6)}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def checked_file(root, name, expected):
    candidate = (root / name).resolve(strict=True)
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise ValueError("Evidence path escapes run directory: " + name)
    raw = candidate.read_bytes()
    if sha(raw) != expected:
        raise ValueError("Evidence hash mismatch: " + name)
    return raw


def events(case):
    origin = case["armed_ps"]
    result = [dict(t=0, kind="armed", label="Program armed; no later host command"),
              dict(t=(case["handoff_ps"] - origin) / 1000, kind="handoff",
                   label="Idle handoff: preconstructed peripheral connected, state preserved")]
    for before, after in zip(case["pin_rows"], case["pin_rows"][1:]):
        if before["event"] == 0 and after["event"] == 1:
            result.append(dict(t=(after["t_ps"] - origin) / 1000, kind="event",
                               label="ASIC raises GPA0 during the INTFB data byte"))
        if before["irq_n"] == 0 and after["irq_n"] == 1:
            result.append(dict(t=(after["t_ps"] - origin) / 1000, kind="clear",
                               label="INTCAPA read clears pending IRQ"))
    for row in case["native_ipc"]:
        message = row["payload"]
        if row["direction"] != "request" or not isinstance(message, dict):
            continue
        if message.get("kind") == "return":
            result.append(dict(t=(row["t_ps"] - origin) / 1000, kind="return",
                               label="Handler service " + str(message["invocation"]) + " returns"))
        elif message.get("kind") == "notification":
            result.append(dict(t=(row["t_ps"] - origin) / 1000, kind="notification",
                               label="Driver delivers a child notification"))
    return sorted(result, key=lambda item: item["t"])


def load_evidence(root):
    root = Path(root).resolve(strict=True)
    audit_raw = (root / "audit.json").read_bytes()
    audit = json.loads(audit_raw)
    if (audit.get("schema") not in ("robust-trigger-native-independent-audit-v2", "robust-trigger-reviewer-native-audit-v1")
            or audit.get("status") != "passed" or audit.get("implementation") != "ours"
            or audit.get("passed_cases") != 84 or audit.get("failed_cases") != 0
            or audit.get("decoded_register_reads") != 336):
        raise ValueError("Viewer requires the corrected passing 84-case ours audit")
    artifacts = audit["artifact_sha256"]
    for required in ("observations.json", "plan.json", "gate-plan.json", "matrix.json",
                     "source-manifest.json", "qualification-firmware.json", "native/manifest.json"):
        if required not in artifacts:
            raise ValueError("Audit is missing required artifact: " + required)
    verified = {name: checked_file(root, name, digest) for name, digest in artifacts.items()}
    source_manifest = json.loads(verified["source-manifest.json"])
    for name, digest in source_manifest.items():
        checked_file(root, "source/" + name, digest)
    native_manifest = json.loads(verified["native/manifest.json"])
    for variant in VARIANTS:
        info = native_manifest["variants"][variant]
        for filename, field in (("source.c", "source_sha256"), ("handler.inc", "excerpt_sha256"),
                                ("shim.c", "shim_sha256"), ("LICENSE.GPL-2.0", "license_sha256")):
            checked_file(root, "native/" + variant + "/" + filename, info[field])
        if not (root / "native" / variant / "NOTICE.txt").is_file():
            raise ValueError("Missing native source attribution notice")
    firmware = json.loads(verified["qualification-firmware.json"])["mcp"]
    if firmware["bits_per_word"] != 16 or len(firmware["engines"]) != 1 or len(firmware["engines"][0]["words"]) != 61:
        raise ValueError("Viewer expects the tested 61-word MCP image")
    bare_firmware = {k: v for k, v in firmware.items() if k != "program_sha256"}
    if sha(json.dumps(bare_firmware, sort_keys=True).encode()) != firmware["program_sha256"]:
        raise ValueError("Firmware identity is inconsistent")
    gate = json.loads(verified["gate-plan.json"])
    if gate["program_sha256"] != firmware["program_sha256"] or gate["clock_hz"] != 20000000:
        raise ValueError("Unexpected native-gate firmware or ASIC clock")
    observations = json.loads(verified["observations.json"])
    reports = audit["results"]
    if len(observations) != 84 or len(reports) != 84:
        raise ValueError("Expected all 84 observations and audit results")
    report_by_id = {r["id"]: r for r in reports}
    if len(report_by_id) != 84:
        raise ValueError("Duplicate audited case identity")
    seen, cases = set(), []
    for case in observations:
        spec = case["spec"]
        key = (spec["prefix"], spec["variant"], spec["half_period_clocks"], spec["phase_ns"])
        if key in seen:
            raise ValueError("Duplicate observed matrix case")
        seen.add(key)
        report = report_by_id[spec["id"]]
        if report["status"] != "passed" or any(report[k] != spec[k] for k in ("prefix", "variant", "half_period_clocks", "phase_ns")):
            raise ValueError("Observed case does not match audit result")
        if spec["implementation"] != "ours" or spec["condition"] != "during_intfb":
            raise ValueError("Unsupported native case")
        final = case["native_final"]
        actual = tuple(final[k] for k in ("delivered", "irq", "lock", "calls", "reads"))
        if actual != EXPECTED[spec["variant"]] or (report["delivered"], report["final_irq"], report["final_lock"]) != actual[:3]:
            raise ValueError("Outcome does not match the documented demonstration")
        origin = case["armed_ps"]
        rows = [[(r["t_ps"] - origin) / 1000, r["scl"], r["sda"], r["event"], r["irq_n"], r["peer_connected"]]
                for r in case["pin_rows"]]
        cases.append(dict(id=spec["id"], **dict(zip(("prefix", "variant", "half_period_clocks", "phase_ns"), key)),
                          end=(case["end_ps"] - origin) / 1000,
                          handoff=(case["handoff_ps"] - origin) / 1000,
                          prefix_start=(case["prefix_begin_ps"] - origin) / 1000,
                          rows=rows, markers=events(case), outcome=final,
                          prefix_frames=report["prefix_frames"], register_reads=report["decoded_reads"]))
    expected_keys = {(p, v, h, phase) for p in PREFIXES for v in VARIANTS for h in (100, 26) for phase in (0, 25)}
    if seen != expected_keys:
        raise ValueError("Observed matrix is incomplete or unexpected")
    return dict(schema="robust-trigger-recorded-viewer-v1", time_unit="ns_after_arming",
                columns=["t", "scl", "sda", "event", "irq_n", "peer_connected"],
                cases=cases, prefixes=PREFIXES, variants=VARIANTS,
                program_sha256=firmware["program_sha256"], observations_sha256=sha(verified["observations.json"]),
                audit_sha256=sha(audit_raw), audited_artifact_sha256=artifacts,
                decoded_register_reads=audit["decoded_register_reads"],
                native_revisions={k: v["revision"] for k, v in native_manifest["variants"].items()})


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Find the race after unrelated traffic</title>
<style>
:root{color-scheme:light;--ink:#162f42;--muted:#526678;--line:#d5e1e5;--teal:#087b70;--paper:#f2f6f5;--rust:#b34c37;--gold:#ad7300}*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--paper);font:16px/1.55 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}main{max-width:1280px;margin:auto;padding:42px 30px 64px}.eyebrow{font-size:12px;letter-spacing:.13em;text-transform:uppercase;color:var(--teal);font-weight:750}h1{font-size:clamp(32px,4.5vw,54px);line-height:1.1;letter-spacing:-.035em;margin:14px 0 18px;max-width:1000px}h2{font-size:24px;line-height:1.2;margin:0 0 9px}h3{font-size:18px;margin:0}.intro{font-size:19px;color:var(--muted);max-width:990px;margin:0 0 22px}.chips{display:flex;gap:10px;flex-wrap:wrap}.chip{padding:7px 12px;background:#eaf6f0;border:1px solid #bad1ca;border-radius:7px;color:#206959;font-size:13px;font-weight:700}.scope{font-size:14px;color:var(--muted);max-width:1100px}.steps{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:28px 0}.box,.workspace,details{background:white;border:1px solid var(--line);border-radius:13px}.box{padding:21px}.box p{font-size:15px;color:var(--muted);margin:9px 0 0}.step{font-size:12px;font-weight:750;letter-spacing:.05em;color:var(--teal);margin-bottom:8px;text-transform:uppercase}.workspace{padding:25px;margin:24px 0}.heading{display:flex;justify-content:space-between;gap:24px}.heading p{max-width:580px;font-size:14px;color:var(--muted);margin:0}.selectors{display:grid;grid-template-columns:2fr 1.4fr 1fr 1fr;gap:12px;margin:22px 0 14px}label{font-size:12px;font-weight:700}select{display:block;width:100%;margin-top:5px;background:#fff;border:1px solid #aabfc8;border-radius:7px;padding:9px;color:var(--ink);font:14px system-ui}button{border:1px solid #b4c7d0;border-radius:7px;padding:8px 12px;background:#f0f5f6;color:var(--ink);font:14px system-ui;cursor:pointer}button.active,button.primary{background:#174f63;border-color:#174f63;color:white}button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible,a:focus-visible{outline:3px solid #d39a25;outline-offset:3px}.controls{display:flex;gap:8px;flex-wrap:wrap}.legend{display:flex;gap:17px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin:15px 0}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}.phase-note{padding:10px 13px;background:#f1f5f7;border-radius:7px;font-size:13px;color:var(--muted)}.trace{border-top:1px solid var(--line);padding-top:18px;margin-top:19px}.tracehead{display:flex;gap:20px;justify-content:space-between}.badge{font-size:16px;font-weight:750;white-space:nowrap}.sub{font-size:13px;color:var(--muted);margin:4px 0 0}.outcomes{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin:7px 0 0}.readout{font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;background:#f2f5f6;border-radius:6px;padding:9px 10px;min-height:36px}.plot-scroll{overflow-x:auto}svg{width:100%;min-width:260px;height:236px;display:block;touch-action:none}.cursorbar{display:flex;align-items:center;gap:12px;margin:17px 0 7px;font-size:13px}input[type=range]{flex:1;min-width:80px;accent-color:#174f63}.cursorbar output{font-variant-numeric:tabular-nums;color:var(--muted);min-width:190px}.events{display:grid;grid-template-columns:1fr 1fr;gap:24px;margin-top:22px}.events ol{padding-left:21px;font-size:14px}.events li{margin:7px 0}.events time{color:var(--muted);font:12px ui-monospace,SFMono-Regular,Consolas,monospace}.callout{padding:18px 20px;margin:25px 0;background:#e7f4ee;border-left:4px solid #388b6b;border-radius:6px}.callout p{font-size:15px;color:#365e51;margin:6px 0 0}details{padding:18px 21px;margin:20px 0}summary{font-weight:700;cursor:pointer}.limits{font-size:14px;color:var(--muted)}.tablewrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px}th,td{padding:9px;text-align:left;border-bottom:1px solid #e3e9eb;white-space:nowrap}th{color:var(--muted)}td button{font-size:12px;padding:5px 8px}.pass{color:var(--teal);font-weight:700}.sources{display:grid;grid-template-columns:repeat(3,1fr);gap:15px}.sources p{font-size:13px;overflow-wrap:anywhere}.provenance{font-size:12px;color:var(--muted);overflow-wrap:anywhere}a{color:#246485}code{font-size:11px}.play-state{min-height:25px;font-size:13px;color:var(--muted);margin:8px 0}.compare-note{font-size:13px;color:var(--muted);margin:8px 0 0}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}
@media(max-width:760px){main{padding:25px 15px}.steps,.events,.sources{grid-template-columns:1fr}.workspace{padding:16px}.heading{display:block}.heading p{margin-top:10px}.selectors{grid-template-columns:1fr 1fr}.tracehead{display:block}.badge{display:block;margin-top:7px}.cursorbar{flex-wrap:wrap}.cursorbar output{min-width:0}.controls button{font-size:13px}.box{padding:18px}}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto}}
</style></head><body><main>
<div class="eyebrow">Programmable ASIC, recorded digital experiment</div>
<h1>Find the race after unrelated traffic</h1>
<p class="intro">Arm once. Let other I2C traffic pass. Place one input edge inside the selected register read and reproduce a real Linux driver's lost interrupt, alongside the upstream repair.</p>
<div class="chips"><span class="chip">84 driver scenarios reproduced</span><span class="chip">336 register reads independently decoded</span><span class="chip">61 instruction words, 20 MHz</span><span class="chip">No host rearming during a record</span></div>
<p class="scope"><strong>Executed:</strong> ASIC RTL, unchanged native C handler excerpts, and a bounded behavioral MCP23017 model. The waveforms below are recorded digital simulation evidence. They are not a board recording, analog simulation, or manufactured-silicon test.</p>
<section class="steps" aria-label="How the demonstration works">
<div class="box"><div class="step">1. Stay armed</div><h3>Recognize the intended read</h3><p>The 61-word program skips the tested prefix and waits for address 0x20, register 0x0E. No host command chooses the trigger time after arming. This program's watchdog is 52.416 ms from initialization.</p></div>
<div class="box"><div class="step">2. Create the late input</div><h3>Raise GPA0 during INTFB</h3><p>The ASIC emits one edge beside the peripheral. It does not drive SDA, SCL, or IRQ. The modeled device captures the input and asserts IRQ while the driver is finishing its interrupt-flag read.</p></div>
<div class="box"><div class="step">3. Inspect the outcome</div><h3>Lose it or deliver it</h3><p>The original handler clears the new interrupt by reading INTCAPA. The complete repair returns early and preserves the pending IRQ for another service. The intermediate repair exposes a retained mutex.</p></div>
</section>
<section class="workspace" aria-labelledby="bench-title">
<div class="heading"><div><h2 id="bench-title">The same trigger. Different driver outcomes.</h2><p>Select any of the 84 audited cases. The companion trace keeps the same traffic prefix, clock cadence and phase, changing only the handler revision.</p></div><p>One declared prefix precedes each native session. Active-low <strong>IRQ_n = 0 means pending</strong>. Time is relative to ASIC arming; controller byte boundaries include fixed setup intervals.</p></div>
<div class="selectors"><label for="prefix">Preceding traffic<select id="prefix"></select></label><label for="variant">Handler to inspect<select id="variant"></select></label><label for="rate">Data clock<select id="rate"><option value="100">100 kHz</option><option value="26">384.6 kHz</option></select></label><label for="phase">Controller phase<select id="phase"><option value="0">0 ns</option><option value="25">25 ns</option></select></label></div>
<div class="controls" aria-label="Waveform interval"><button data-view="prefix">1. Traffic &amp; handoff</button><button data-view="input">2. Input edge</button><button data-view="outcome">3. Driver consequence</button><button data-view="full" class="active">Whole recording</button></div>
<div class="legend"><span><i class="dot" style="background:#687d91"></i>Idle model handoff</span><span><i class="dot" style="background:#ad7300"></i>ASIC input edge</span><span><i class="dot" style="background:#b34c37"></i>IRQ cleared</span><span><i class="dot" style="background:#087b70"></i>Child notification</span></div>
<p class="phase-note"><strong>Fixture boundary:</strong> the prefix is recorded resolved-wire stimulus while the MCP model is disconnected from the bus. At idle, the preconstructed model connects with its state unchanged. The ASIC remains armed. The subsequent driver and peripheral exchange is coupled; the model does not generate the prefix replies.</p>
<div class="trace"><div class="tracehead"><div><h3 id="a-title"></h3><p id="a-sub" class="sub"></p></div><span id="a-badge" class="badge"></span></div><p id="a-outcomes" class="outcomes"></p><div class="plot-scroll"><svg id="a-plot" viewBox="0 0 500 236" role="img" aria-label="Selected recorded SCL, SDA, GPA0 and active-low IRQ waveforms"></svg></div><div id="a-readout" class="readout"></div></div>
<div class="trace"><div class="tracehead"><div><h3 id="b-title"></h3><p id="b-sub" class="sub"></p></div><span id="b-badge" class="badge"></span></div><p id="b-outcomes" class="outcomes"></p><div class="plot-scroll"><svg id="b-plot" viewBox="0 0 500 236" role="img" aria-label="Companion recorded SCL, SDA, GPA0 and active-low IRQ waveforms"></svg></div><div id="b-readout" class="readout"></div></div>
<div class="cursorbar"><button id="play" class="primary" aria-pressed="false">Play cursor</button><label for="cursor">Shared cursor</label><input id="cursor" type="range" min="0" max="1000" value="0"><output id="cursor-time"></output></div>
<p class="compare-note">Playback moves a cursor across existing samples in about 12 seconds. It does not run the design or imply real-time playback. Hover or drag over either trace to inspect a time; use the slider for keyboard control.</p><p id="play-state" class="play-state" aria-live="polite"></p>
<div class="events"><div><h3 id="a-events-title">Selected chronology</h3><ol id="a-events"></ol></div><div><h3 id="b-events-title">Companion chronology</h3><ol id="b-events"></ol></div></div>
</section>
<div class="callout"><strong>What the new program adds</strong><p>The original demonstration needed the target transfer first. This program stays armed across the seven tested prefix conditions, then produces the same source-grounded driver failure and repair outcomes. No debugger-added clock stretch or host decision selects the edge.</p></div>
<details><summary>All 84 cases and their actual outcomes</summary><p class="limits">Seven prefixes × three authentic handler revisions × two bus cadences × two phases. “Reproduced” means the predefined result occurred; it includes the original lost event and the intermediate repair's retained mutex. All 84 waveforms are selectable above or through this table.</p><div class="tablewrap"><table><thead><tr><th>Traffic prefix</th><th>Handler</th><th>Clock</th><th>Phase</th><th>Notifications</th><th>IRQ pending</th><th>Mutex held</th><th>Result</th><th>Record</th></tr></thead><tbody id="case-rows"></tbody></table></div></details>
<details><summary>Scope and limitations</summary><p class="limits">This is one prefix followed by a native driver session, not arbitrary-stream recovery or indefinite arming. The 52.416 ms watchdog bounds the wait. The peripheral model uses the documented fixture state, one rising Port A input, sequential register reads and ideal digital IRQ propagation. It is not a complete MCP23017 or a full Linux kernel. The native harness controls shared-IRQ service opportunities and scheduling.</p><p class="limits">The independent audit checks actual clock phase, decoded register reads, unchanged model state at handoff, the observed trigger edge, host inactivity and output ownership. This page binds to that corrected 84-case audit and preserves each recording. It does not establish physical operation, analog margins, a new Linux bug, faster human debugging or superiority over other programmable stimulus tools.</p></details>
<details><summary>Authentic driver source, attribution and licenses</summary><p class="limits">The executed native handlers are unchanged excerpts of Linux driver history. The transport, mutex and IRQ-service environment is a harness. Complete corresponding source, the excerpt, harness and GPL notice are retained for every revision. Linux code is not synthesized into the ASIC.</p><div class="sources">@@SOURCES@@</div><ul class="limits">
  <li><a href="source/LICENSE">ASIC / tooling license</a></li>
  <li><a href="source/experiments/mcp23017_autonomous/peer.py">Bounded peripheral model used</a></li>
  <li><a href="native/manifest.json">Native build manifest</a></li>
  <li><a href="source-manifest.json">Executed source manifest</a></li>
</ul></details>
<footer class="provenance"><strong>Recorded evidence provenance</strong><p>Every plotted signal comes directly from a recorded public-pin sample; step lines hold the last sample until its next transition. No waveform is invented by this page. Markers come from recorded pin edges, the explicit model handoff, or native-handler messages.</p><p>Observation SHA-256: <code>@@OBS_SHA@@</code><br>Independent audit SHA-256: <code>@@AUDIT_SHA@@</code><br>Embedded evidence SHA-256: <code>@@DATA_SHA@@</code><br>Loaded MCP program SHA-256: <code>@@PROGRAM_SHA@@</code></p><ul>
  <li><a href="observations.json">Full observations</a></li>
  <li><a href="audit.json">Independent audit</a></li>
  <li><a href="plan.json">Frozen qualification plan</a></li>
  <li><a href="gate-plan.json">Native fixture declaration</a></li>
  <li><a href="qualification-firmware.json">Loaded instruction words</a></li>
  <li><a href="viewer.json">Viewer receipt</a></li>
</ul></footer>
</main><script type="application/json" id="evidence-data">@@DATA@@</script><script>
'use strict';
const data=JSON.parse(document.getElementById('evidence-data').textContent);
const $=id=>document.getElementById(id), NS='http://www.w3.org/2000/svg';
const fields=[['SCL',1,'#3578a0'],['SDA',2,'#63778a'],['GPA0',3,'#ad7300'],['IRQ_n',4,'#087b70']];
const markerColors={armed:'#87949c',handoff:'#687d91',event:'#ad7300',clear:'#b34c37',return:'#687d91',notification:'#087b70'};
const descriptions={old:'Reads INTCAPA after zero INTF; the newly captured event is cleared.',race_fix:'Returns early, but keeps the mutex held; the pending input is not delivered.',complete_fix:'Returns early and releases the mutex; a second IRQ service delivers the input.'};
let selected,companion,view='full',cursorFraction=0,playing=false,lastFrame=null,animation=null;
function option(value,label){const n=document.createElement('option');n.value=value;n.textContent=label;return n;}
for(const[k,v]of Object.entries(data.prefixes))$('prefix').append(option(k,v));
for(const[k,v]of Object.entries(data.variants))$('variant').append(option(k,v));
$('prefix').value='other_address';$('variant').value='old';
function svgEl(tag,attrs={},text=''){const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text)n.textContent=text;return n;}
function time(t){return(t/1000).toFixed(2)+' µs';}
function at(c,t){let a=0,b=c.rows.length;while(a<b){const m=(a+b)>>1;if(c.rows[m][0]<=t)a=m+1;else b=m;}return c.rows[Math.max(0,a-1)];}
function interval(){const event=selected.markers.find(m=>m.kind==='event').t;const end=Math.max(selected.end,companion.end);if(view==='prefix')return[0,Math.min(end,selected.handoff+120000)];if(view==='input')return[Math.max(0,event-40000),event+50000];if(view==='outcome'){const marks=[...selected.markers,...companion.markers].filter(m=>['clear','notification','return'].includes(m.kind));return[Math.max(selected.handoff,event-50000),Math.min(end,Math.max(...marks.map(m=>m.t))+60000)];}return[0,end];}
function draw(c,key){const svg=$(key+'-plot'),[lo,hi]=interval(),width=Math.max(260,svg.getBoundingClientRect().width),L=56,R=width-12,W=R-L;svg.replaceChildren();svg.setAttribute('viewBox','0 0 '+width+' 236');const x=t=>L+(t-lo)/(hi-lo)*W,stop=Math.min(hi,c.end),cursor=lo+(hi-lo)*cursorFraction;
 if(lo<c.handoff){const right=Math.min(R,x(c.handoff));if(right>L)svg.append(svgEl('rect',{x:L,y:19,width:right-L,height:174,fill:'#eef2f8'}));}
 const ticks=width<500?2:5;for(let i=0;i<=ticks;i++){const t=lo+(hi-lo)*i/ticks;svg.append(svgEl('line',{x1:x(t),x2:x(t),y1:20,y2:193,stroke:'#e0e8eb'}),svgEl('text',{x:x(t),y:224,'text-anchor':i===0?'start':i===ticks?'end':'middle',fill:'#6a7c88','font-size':10},time(t)));}
 fields.forEach(([name,index,color],i)=>{const base=53+i*43,y=v=>base-(v?23:0);svg.append(svgEl('text',{x:0,y:base-7,fill:color,'font-size':12,'font-weight':650},name),svgEl('line',{x1:L,x2:R,y1:base,y2:base,stroke:'#e8eef1'}));let previous=at(c,lo)[index],d='M '+x(lo)+' '+y(previous);for(const row of c.rows){if(row[0]<=lo||row[0]>stop)continue;if(row[index]!==previous){d+=' H '+x(row[0])+' V '+y(row[index]);previous=row[index];}}d+=' H '+x(stop);svg.append(svgEl('path',{d,fill:'none',stroke:color,'stroke-width':1.8,'vector-effect':'non-scaling-stroke'}));});
 if(c.end<hi){const left=Math.max(L,x(c.end));svg.append(svgEl('rect',{x:left,y:19,width:Math.max(0,R-left),height:174,fill:'#eef1f2',opacity:.95}),svgEl('text',{x:R-4,y:106,'text-anchor':'end',fill:'#657b88','font-size':10},'Recording ended'));}
 for(const m of c.markers){if(m.t<lo||m.t>hi)continue;const line=svgEl('line',{x1:x(m.t),x2:x(m.t),y1:13,y2:193,stroke:markerColors[m.kind],'stroke-width':1.4,'stroke-dasharray':'4 4'});line.append(svgEl('title',{},m.label+', '+time(m.t)));svg.append(line,svgEl('circle',{cx:x(m.t),cy:13,r:3.5,fill:markerColors[m.kind]}));}
 svg.append(svgEl('line',{x1:x(cursor),x2:x(cursor),y1:19,y2:193,stroke:'#132d43','stroke-dasharray':'2 3'}));const values=at(c,cursor);$(key+'-readout').textContent=cursor>c.end?'Recording ended; no later pin values are claimed.':fields.map(([name,index])=>name+' = '+values[index]).join('   ')+'   |   '+(values[5]?'Coupled peripheral':'Bus-isolated prefix')+'   |   '+(values[4]===0?'IRQ pending':'IRQ inactive');
 svg.onpointermove=e=>{if(playing||(e.pointerType==='touch'&&e.buttons!==1))return;const r=svg.getBoundingClientRect(),pixel=(e.clientX-r.left)*width/r.width;cursorFraction=Math.max(0,Math.min(1,(pixel-L)/W));$('cursor').value=Math.round(cursorFraction*1000);render();};
}
function render(){draw(selected,'a');draw(companion,'b');const[lo,hi]=interval(),t=lo+(hi-lo)*cursorFraction;$('cursor-time').textContent=time(t)+' after arming';const phase=t<selected.handoff?'Before the idle handoff: the model is disconnected; no event is emitted.':t<selected.markers.find(m=>m.kind==='event').t?'Native driver traffic: waiting for the selected INTFB edge.':'The input edge has occurred. Inspect IRQ and the handler chronology.';if($('play-state').textContent!==phase)$('play-state').textContent=phase;}
function stop(){playing=false;lastFrame=null;if(animation!==null)cancelAnimationFrame(animation);animation=null;$('play').textContent='Play cursor';$('play').setAttribute('aria-pressed','false');}
function frame(now){if(!playing)return;if(lastFrame!==null)cursorFraction=Math.min(1,cursorFraction+(now-lastFrame)/12000);lastFrame=now;$('cursor').value=Math.round(cursorFraction*1000);render();if(cursorFraction>=1)stop();else animation=requestAnimationFrame(frame);}
function fill(c,key){$(key+'-title').textContent=data.variants[c.variant];$(key+'-sub').textContent=descriptions[c.variant];$(key+'-badge').textContent=c.outcome.delivered+' notification'+(c.outcome.delivered===1?'':'s');$(key+'-badge').style.color=c.variant==='complete_fix'?'#087b70':'#b34c37';$(key+'-outcomes').textContent='Final IRQ pending: '+c.outcome.irq+', Mutex held: '+c.outcome.lock+', Handler services: '+c.outcome.calls+', Register reads: '+c.outcome.reads;$(key+'-events-title').textContent=data.variants[c.variant]+' chronology';$(key+'-events').replaceChildren();for(const m of c.markers){const li=document.createElement('li'),clock=document.createElement('time');clock.textContent=time(m.t);li.append(document.createTextNode(m.label+' '),clock);$(key+'-events').append(li);}}
function choose(){stop();selected=data.cases.find(c=>c.prefix===$('prefix').value&&c.variant===$('variant').value&&c.half_period_clocks===Number($('rate').value)&&c.phase_ns===Number($('phase').value));const variant=selected.variant==='complete_fix'?'old':'complete_fix';companion=data.cases.find(c=>c.prefix===selected.prefix&&c.variant===variant&&c.half_period_clocks===selected.half_period_clocks&&c.phase_ns===selected.phase_ns);fill(selected,'a');fill(companion,'b');cursorFraction=0;$('cursor').value=0;render();}
for(const id of ['prefix','variant','rate','phase'])$(id).onchange=choose;
for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>{stop();view=b.dataset.view;for(const other of document.querySelectorAll('[data-view]'))other.classList.toggle('active',other===b);cursorFraction=0;$('cursor').value=0;render();};
$('cursor').oninput=e=>{stop();cursorFraction=Number(e.target.value)/1000;render();};$('play').onclick=()=>{if(playing){stop();return;}if(cursorFraction>=1)cursorFraction=0;playing=true;lastFrame=null;$('play').textContent='Pause cursor';$('play').setAttribute('aria-pressed','true');animation=requestAnimationFrame(frame);};
for(const c of data.cases){const tr=document.createElement('tr');for(const text of [data.prefixes[c.prefix],data.variants[c.variant],c.half_period_clocks===100?'100 kHz':'384.6 kHz',c.phase_ns+' ns',c.outcome.delivered,c.outcome.irq,c.outcome.lock,'Reproduced']){const td=document.createElement('td');td.textContent=text;if(text==='Reproduced')td.className='pass';tr.append(td);}const td=document.createElement('td'),b=document.createElement('button');b.textContent='Inspect';b.setAttribute('aria-label','Inspect '+c.id);b.onclick=()=>{$('prefix').value=c.prefix;$('variant').value=c.variant;$('rate').value=c.half_period_clocks;$('phase').value=c.phase_ns;choose();$('bench-title').scrollIntoView({block:'start'});$('prefix').focus({preventScroll:true});};td.append(b);tr.append(td);$('case-rows').append(tr);}
window.addEventListener('resize',render);document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});choose();
</script></body></html>'''


def generate(output):
    root = Path(output).resolve(strict=True)
    destinations = [root / "index.html", root / "viewer.json"]
    if any(path.exists() for path in destinations):
        raise FileExistsError("Viewer outputs already exist; choose a fresh populated directory")
    payload = load_evidence(root)
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    sources = []
    for variant, label in VARIANTS.items():
        sources.append('<div><h3>' + html.escape(label) + '</h3><p>Linux revision <code>'
                       + html.escape(payload["native_revisions"][variant]) + '</code></p><ul>'
                       + ''.join('<li><a href="native/' + variant + '/' + filename + '">' + title + '</a></li>'
                                    for filename, title in (("source.c", "Complete source"), ("handler.inc", "Executed excerpt"),
                                                            ("shim.c", "Harness"), ("LICENSE.GPL-2.0", "GPL-2.0"), ("NOTICE.txt", "Notice")))
                       + '</ul></div>')
    replacements = {"DATA": encoded, "SOURCES": "".join(sources),
                    "OBS_SHA": payload["observations_sha256"], "AUDIT_SHA": payload["audit_sha256"],
                    "DATA_SHA": sha(encoded.encode()), "PROGRAM_SHA": payload["program_sha256"]}
    page = PAGE
    for key, value in replacements.items():
        page = page.replace("@@" + key + "@@", value)
    with destinations[0].open("x", encoding="utf-8") as stream:
        stream.write(page)
    receipt = dict(schema="robust-trigger-viewer-receipt-v1", cases=84,
                   plotted_pin_rows=sum(len(c["rows"]) for c in payload["cases"]),
                   html_sha256=sha(destinations[0].read_bytes()), embedded_evidence_sha256=sha(encoded.encode()),
                   observations_sha256=payload["observations_sha256"], audit_sha256=payload["audit_sha256"],
                   generator_sha256=sha(Path(__file__).read_bytes()),
                   scope="Recorded RTL digital evidence, all 84 corrected native cases; no simulation is run by the viewer")
    with destinations[1].open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True, help="Fresh populated native-run directory containing audit.json")
    args = parser.parse_args()
    print(json.dumps(generate(args.run), indent=2))


if __name__ == "__main__":
    main()
