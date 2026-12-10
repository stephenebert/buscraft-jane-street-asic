#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render all fresh repair cases from recorded public pins and decoded audits."""
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_evidence(directory):
    directory = Path(directory).resolve()
    cases, audits = [], {}
    for stage, count in (("qualification", 112), ("lifetime", 24), ("native", 84)):
        root = directory / stage
        audit = json.loads((root / "audit.json").read_text())
        if audit["status"] != "passed" or audit["passed_cases"] != count or audit["failed_cases"] != 0:
            raise ValueError("Viewer requires every fresh repair gate to pass")
        for name, digest in audit["artifact_sha256"].items():
            path = (root / name).resolve(strict=True)
            if not path.is_relative_to(root) or sha(path) != digest:
                raise ValueError("Viewer artifact binding differs: " + name)
        audits[stage] = sha(root / "audit.json")
        raw = json.loads((root / "observations.json").read_text())
        raw = raw if stage == "native" else raw["cases"]
        reports = audit["results"] if stage == "native" else audit["cases"]
        if len(raw) != count or len(reports) != count:
            raise ValueError("Viewer coverage changed")
        by_id = {r["id"]: r for r in reports}
        for case in raw:
            spec = case["spec"]
            identifier = spec["id"]
            report = by_id[identifier]
            if report["status"] != "passed":
                raise ValueError("Viewer case is not independently passed")
            rows = case["pin_rows"] if stage == "native" else case["rows"]
            origin = case["armed_ps"] if stage == "native" else 0
            signals = [[(r["t_ps"] - origin) / 1000, r["scl"], r["sda"], r["event"], r["irq_n"]] for r in rows]
            markers = [dict(t=(b["t_ps"] - origin) / 1000, label="ASIC event rises")
                for a, b in zip(rows, rows[1:]) if not a["event"] and b["event"]]
            if stage == "native":
                markers.append(dict(t=(case["handoff_ps"] - origin) / 1000, label="Idle handoff; peripheral state preserved"))
                for entry in case["native_ipc"]:
                    message = entry["payload"]
                    if entry["direction"] == "request" and message.get("kind") in ("return", "notification"):
                        markers.append(dict(t=(entry["t_ps"] - origin) / 1000,
                            label="Child notification" if message["kind"] == "notification" else "Native handler returns"))
                outcome = {k: case["native_final"][k] for k in ("delivered", "irq", "lock", "calls", "reads")}
            else:
                outcome = dict(final_event=rows[-1]["event"], latency_ps=report["latency_ps"])
            cases.append(dict(stage=stage, id=identifier, spec=spec, rows=signals, outcome=outcome,
                              markers=sorted(markers, key=lambda m: m["t"]),
                              raw_path=stage + "/observations.json" if stage == "native" else stage + "/raw/" + identifier + ".csv"))
    firmware = json.loads((directory / "qualification/firmware.json").read_text())
    if len(firmware["mcp"]["engines"][0]["words"]) != 64 or len(firmware["changed"]["engines"][0]["words"]) != 57:
        raise ValueError("Viewer repair image changed")
    return dict(schema="release-trigger-repair-recorded-view-v1", time_unit="ns_after_arming", cases=cases,
                audit_sha256=audits, program_sha256=firmware["mcp"]["program_sha256"])


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Transaction lifetime repair: recorded reviewer evidence</title>
<style>
:root{color-scheme:light;--ink:#143149;--muted:#526875;--teal:#077668;--line:#dce6e9}*{box-sizing:border-box}body{margin:0;background:#f4f7f8;color:var(--ink);font:16px/1.55 system-ui,sans-serif}main{max-width:1120px;margin:auto;padding:40px 24px 70px}a{color:var(--teal)}header{margin-bottom:30px}.eyebrow{letter-spacing:.13em;text-transform:uppercase;font-size:12px;color:var(--teal);font-weight:700}h1{font-size:clamp(30px,4vw,48px);letter-spacing:-.04em;line-height:1.12;max-width:820px}h2{font-size:23px;margin:0 0 14px}p{max-width:900px}.lede{font-size:19px;color:var(--muted)}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:25px 0}.metric,section{background:white;border:1px solid var(--line);border-radius:12px;padding:22px}.metric b{font-size:31px;display:block}.metric span{font-size:13px;color:var(--muted)}section{margin-top:22px}.controls{display:flex;flex-wrap:wrap;gap:16px;margin:18px 0}label{display:grid;gap:5px;font-size:13px;font-weight:650}select,button{padding:10px;border:1px solid #aabcc5;border-radius:6px;background:white;color:var(--ink);font:inherit}select{max-width:100%}#case{max-width:690px}#plot{width:100%;height:275px;background:#fafcfd;border-radius:7px}input[type=range]{width:100%}#readout,code{font:12px/1.65 ui-monospace,monospace;overflow-wrap:anywhere}.scope,.small{font-size:14px;color:var(--muted)}.outcome{padding:12px 16px;background:#eff8f5;border-left:3px solid var(--teal);overflow-wrap:anywhere}table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;border-bottom:1px solid var(--line);padding:9px}th{color:var(--muted)}.scroll{overflow:auto}summary{cursor:pointer;font-weight:650}li{margin:5px 0}.links{display:flex;gap:18px;flex-wrap:wrap}.passed{color:var(--teal);font-weight:650}:focus-visible{outline:3px solid #f0bc48;outline-offset:3px}@media(max-width:650px){main{padding:25px 14px}.metrics{grid-template-columns:repeat(2,1fr)}section{padding:16px}.controls{display:grid}}
</style></head><body><main>
<header><a href="../index.html">← All reviewer demonstrations</a><p class="eyebrow">Fresh execution, independent raw-wire checks</p>
<h1>A short read ends the trigger’s transaction.</h1><p class="lede">The repaired MCP program checks the controller’s ACK before counting byte 1. After a NACK, it returns to START recognition so unrelated clocks cannot complete a stale trigger.</p>
<div class="metrics"><div class="metric"><b>112</b><span>recognition cases passed</span></div><div class="metric"><b>24</b><span>lifetime cases passed</span></div><div class="metric"><b>84</b><span>native cases passed</span></div><div class="metric"><b>64</b><span>MCP instruction words</span></div></div>
<p class="scope">The alternate byte-0 recipe uses 57 words. Both fit the unchanged 64-word program memory and use the unchanged public loader and RTL. Discovery was source-guided; these are directed regression results.</p></header>
<section><h2>Inspect a recorded case</h2><p class="small">Choose any case from the three complete matrices. The plot holds each recorded public-pin sample until the next transition. Its cursor reads saved evidence; this page runs no simulator.</p>
<div class="controls"><label>Gate<select id="stage"><option value="lifetime">24 transaction-lifetime cases</option><option value="qualification">112 recognition cases</option><option value="native">84 native-handler cases</option></select></label><label>Recorded case<select id="case"></select></label></div>
<p id="outcome" class="outcome"></p><svg id="plot" role="img" aria-label="Recorded SCL, SDA, event and IRQ signals"></svg>
<label>Recorded-time cursor<input id="cursor" type="range" min="0" max="1000" value="0"></label><p id="readout" aria-live="polite"></p>
<ul id="markers"></ul><p class="links"><a id="raw" href="lifetime/observations.json">Raw case evidence</a><a id="audit" href="lifetime/audit.json">Independent gate audit</a></p></section>
<section><h2>What the gates establish</h2><p><strong>Recognition:</strong> seven preceding-traffic forms, two recipes, two rates, two phases, and target present or absent. <strong>Lifetime:</strong> complete and short reads, followed by unrelated or target traffic, including both STOP and repeated START termination. <strong>Native regression:</strong> all seven prefixes, two rates and two observed phases for each of three historical handlers; 336 independently decoded register reads.</p>
<p class="small">The native prefix is prescribed resolved-wire stimulus with the peripheral disconnected. At idle, the preconstructed peripheral connects with unchanged state. The authentic handler excerpts then communicate through explicit transport, mutex and IRQ-service shims. Original handler: input lost; intermediate repair: IRQ pending and mutex held; complete upstream repair: one input delivered. This is not a running Linux kernel.</p>
<details><summary>All 220 independently passed cases</summary><div class="scroll"><table><thead><tr><th>Gate</th><th>Case</th><th>Result</th><th>Inspect</th></tr></thead><tbody id="case-rows"></tbody></table></div></details></section>
<section><h2>Evidence and source</h2><p class="links"><a href="report.json">Release repair report</a><a href="qualification/firmware.json">Exact loaded words</a><a href="qualification/repair-plan.json">Frozen repair plan</a><a href="native/source-manifest.json">Source manifest</a><a href="native/container-config.json">Actual container configuration</a><a href="viewer.json">Viewer receipt</a></p>
<p>Native corresponding source, unchanged excerpts, harness and notices are retained for each historical revision:</p><ul>
<li><a href="native/native/old/source.c">Original source</a>
  <ul>
    <li><a href="native/native/old/handler.inc">Executed excerpt</a></li>
    <li><a href="native/native/old/shim.c">Harness</a></li>
    <li><a href="native/native/old/NOTICE.txt">Notice</a></li>
    <li><a href="native/native/old/LICENSE.GPL-2.0">GPL-2.0</a></li>
  </ul>
</li>
<li><a href="native/native/race_fix/source.c">Intermediate source</a>
  <ul>
    <li><a href="native/native/race_fix/handler.inc">Executed excerpt</a></li>
    <li><a href="native/native/race_fix/shim.c">Harness</a></li>
    <li><a href="native/native/race_fix/NOTICE.txt">Notice</a></li>
    <li><a href="native/native/race_fix/LICENSE.GPL-2.0">GPL-2.0</a></li>
  </ul>
</li>
<li><a href="native/native/complete_fix/source.c">Complete repair source</a>
  <ul>
    <li><a href="native/native/complete_fix/handler.inc">Executed excerpt</a></li>
    <li><a href="native/native/complete_fix/shim.c">Harness</a></li>
    <li><a href="native/native/complete_fix/NOTICE.txt">Notice</a></li>
    <li><a href="native/native/complete_fix/LICENSE.GPL-2.0">GPL-2.0</a></li>
  </ul>
</li></ul>
<p class="small">These are bounded digital RTL results. No physical silicon, analog timing, full-kernel execution, automatic bug discovery or comparative debugging advantage is claimed. Earlier failed lifetime evidence and original reviewer results remain separate and unchanged.</p><p class="small">MCP program SHA-256: <code>@@PROGRAM@@</code></p></section>
</main><script type="application/json" id="evidence-data">@@DATA@@</script><script>
'use strict';const evidence=JSON.parse(document.getElementById('evidence-data').textContent),$=id=>document.getElementById(id),NS='http://www.w3.org/2000/svg';let selected;
function el(tag,attrs={},text=''){const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text)n.textContent=text;return n;}
function at(t){let a=0,b=selected.rows.length;while(a<b){const m=(a+b)>>1;if(selected.rows[m][0]<=t)a=m+1;else b=m;}return selected.rows[Math.max(0,a-1)];}
function draw(){const svg=$('plot'),width=Math.max(280,svg.getBoundingClientRect().width),left=62,right=width-16,end=selected.rows.at(-1)[0],x=t=>left+t/end*(right-left);svg.replaceChildren();svg.setAttribute('viewBox','0 0 '+width+' 275');for(let i=0;i<5;i++){const t=end*i/4;svg.append(el('line',{x1:x(t),x2:x(t),y1:16,y2:230,stroke:'#e2eaed'}),el('text',{x:x(t),y:254,'text-anchor':i===0?'start':i===4?'end':'middle','font-size':11,fill:'#526875'},(t/1000).toFixed(1)+' µs'));}
const fields=[['SCL',1,'#3578a0'],['SDA',2,'#63778a'],['Event',3,'#ad7300'],['IRQ_n',4,'#077668']];fields.forEach(([name,index,color],i)=>{const base=57+i*51,y=v=>base-(v?26:0);let value=selected.rows[0][index],d='M '+left+' '+y(value);for(const row of selected.rows){if(row[index]!==value){d+=' H '+x(row[0])+' V '+y(row[index]);value=row[index];}}d+=' H '+right;svg.append(el('text',{x:0,y:base-9,'font-size':12,fill:color},name),el('path',{d,fill:'none',stroke:color,'stroke-width':1.7}));});const t=Number($('cursor').value)/1000*end,row=at(t);svg.append(el('line',{x1:x(t),x2:x(t),y1:16,y2:230,stroke:'#143149','stroke-dasharray':'3 3'}));$('readout').textContent=(t/1000).toFixed(3)+' µs after arming, '+fields.map(([name,index])=>name+' = '+row[index]).join(', ');}
function choose(){selected=evidence.cases.find(c=>c.stage===$('stage').value&&c.id===$('case').value);$('cursor').value=0;$('outcome').textContent='Passed, '+Object.entries(selected.outcome).map(([k,v])=>k.replaceAll('_',' ')+': '+(v===null?'not applicable':v)).join(', ');$('raw').href=selected.raw_path;$('audit').href=selected.stage+'/audit.json';$('markers').replaceChildren();for(const marker of selected.markers){const li=document.createElement('li');li.textContent=(marker.t/1000).toFixed(3)+' µs: '+marker.label;$('markers').append(li);}draw();}
function stage(){const select=$('case');select.replaceChildren();for(const c of evidence.cases.filter(c=>c.stage===$('stage').value)){const o=document.createElement('option');o.value=c.id;o.textContent=c.id;select.append(o);}choose();}
$('stage').onchange=stage;$('case').onchange=choose;$('cursor').oninput=draw;window.addEventListener('resize',draw);
for(const c of evidence.cases){const tr=document.createElement('tr');for(const value of [c.stage,c.id,'Passed']){const td=document.createElement('td');td.textContent=value;if(value==='Passed')td.className='passed';tr.append(td);}const td=document.createElement('td'),button=document.createElement('button');button.textContent='Inspect';button.setAttribute('aria-label','Inspect '+c.id);button.onclick=()=>{$('stage').value=c.stage;stage();$('case').value=c.id;choose();$('stage').scrollIntoView({block:'center'});$('case').focus({preventScroll:true});};td.append(button);tr.append(td);$('case-rows').append(tr);}stage();
</script></body></html>'''


def render(payload):
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    return PAGE.replace("@@DATA@@", encoded).replace("@@PROGRAM@@", payload["program_sha256"])


def generate(directory):
    directory = Path(directory).resolve()
    if any((directory / name).exists() for name in ("index.html", "viewer.json")):
        raise FileExistsError("Viewer output already exists")
    payload = load_evidence(directory)
    (directory / "index.html").write_text(render(payload))
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    receipt = dict(schema="release-trigger-repair-viewer-v1", qualification_cases=112, lifetime_cases=24, native_cases=84,
        html_sha256=sha(directory / "index.html"), evidence_sha256=hashlib.sha256(encoded.encode()).hexdigest(),
        generator_sha256=sha(__file__))
    (directory / "viewer.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt
