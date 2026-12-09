#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Present selected recorded traces and link every complete recipe packet."""
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_evidence(directory):
    directory = Path(directory)
    audit = json.loads((directory / "audit.json").read_text())
    if audit["status"] != "passed" or len(audit["runs"]) != 8:
        raise ValueError("Viewer requires the complete independently audited chapter")
    traces = []
    for run in audit["runs"]:
        root = directory / "runs" / run["id"]
        if sha(root / "report.json") != run["packet_report_sha256"]:
            raise ValueError("Viewer packet audit changed")
        report = json.loads((root / "report.json").read_text())
        if sha(root / "observations.json") != report["artifact_sha256"]["observations.json"]:
            raise ValueError("Viewer observations changed")
        wanted = ("lifetime-short_unrelated_stop-h5000000-p0" if run["id"] in
                  ("calibration", "external_repaired", "original_short_read") else
                  "robust-none-target1-h5000000-p0")
        observation = next(c for c in json.loads((root / "observations.json").read_text())["cases"] if c["id"] == wanted)
        verdict = next(c for c in report["cases"] if c["id"] == wanted)
        traces.append(dict(run=run["id"], id=wanted, status=verdict["status"],
            expected_window_ps=verdict["expected_window_ps"], failures=verdict["requirement_failures"],
            rows=[[r["t_ps"] / 1_000_000, r["scl"], r["sda"], r["event"]] for r in observation["rows"]],
            rises_us=[t / 1_000_000 for t in verdict["event_rises_ps"]],
            raw_path="runs/" + run["id"] + "/raw/" + wanted + ".csv"))
    return dict(hardware_profile=audit["hardware_profile"], engine=audit["engine"], schema="recipe-preflight-reviewer-recorded-v1", runs=audit["runs"], traces=traces,
                runtime_image_id=audit["runtime_image_id"],
                **{k:audit[k] for k in ("pin_mapping", "writable_mask") if k in audit})


PAGE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Check the trigger you intend to load</title><style>
:root{color-scheme:light;--ink:#15354a;--muted:#516979;--line:#dce5e9;--teal:#057265}*{box-sizing:border-box}body{margin:0;background:#f3f7f8;color:var(--ink);font:16px/1.55 system-ui,sans-serif}main{max-width:1120px;margin:auto;padding:35px 24px 70px}h1{font-size:clamp(32px,5vw,52px);line-height:1.08;letter-spacing:-.04em;max-width:850px}h2{font-size:24px;margin:0 0 12px}a{color:var(--teal)}.kicker{text-transform:uppercase;letter-spacing:.12em;font-size:12px;font-weight:700;color:var(--teal)}.lede{font-size:20px;max-width:870px;color:var(--muted)}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:26px 0}.metric,section{padding:22px;border:1px solid var(--line);background:white;border-radius:12px}.metric b{font-size:31px;display:block}.metric span,.small{font-size:14px;color:var(--muted)}section{margin-top:22px}.controls{display:flex;flex-wrap:wrap;gap:18px;align-items:end}label{font-size:14px;font-weight:600;display:grid;gap:6px}select,button{padding:10px;border:1px solid #a8bdc5;border-radius:6px;background:white;color:var(--ink);font:inherit}#plot{width:100%;height:240px;background:#f9fbfc}input[type=range]{width:100%}.outcome{padding:12px 15px;background:#edf6f3;border-left:3px solid var(--teal)}.rejected{background:#fff4e7;border-color:#a46510}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:10px;border-bottom:1px solid var(--line)}th{color:var(--muted)}code{font:13px/1.5 ui-monospace,monospace;overflow-wrap:anywhere}pre{white-space:pre-wrap;background:#eef4f6;padding:16px;border-radius:8px}.links{display:flex;flex-wrap:wrap;gap:18px}li{margin:7px 0}:focus-visible{outline:3px solid #e9b74b;outline-offset:3px}@media(max-width:650px){main{padding:24px 14px}.metrics{grid-template-columns:repeat(2,1fr)}section{padding:16px}select{max-width:100%}.controls{display:grid}}
</style></head><body><main><a href="../index.html">← All reviewer demonstrations</a><p class="kicker">Fresh reviewer execution · @@HARDWARE@@</p>
<h1>Check the trigger you intend to load.</h1><p class="lede">Change an address or register without editing the simulator. Check the actual firmware against the requested event, then inspect the recorded transaction when it fails.</p>
<div class="metrics"><div class="metric"><b>4</b><span>new recipe regressions</span></div><div class="metric"><b>120</b><span>histories per candidate</span></div><div class="metric"><b>2</b><span>flawed controls rejected</span></div><div class="metric"><b>960</b><span>fresh simulated histories</span></div></div>
<p class="small">All eight candidate runs are fresh: four published recipe adaptations, a current MCP calibration, the same corrected image supplied as HEX, and two negative controls. This repeats regression examples; it does not rerun the earlier AI operator comparison.</p>
<section><h2>A stale instruction file should fail the intended request.</h2><p>The developer requests register <code>0x0e</code> but supplies firmware for <code>0x0f</code>. Successful compilation cannot catch that mismatch. The checker reconstructs the wire transaction and rejects the candidate when the requested event is missing or an unintended one appears. It preserves the evidence and does not issue <code>qualified.hex</code>.</p>
<pre><code>python3 tools/qualify_trigger.py --recipe request.json \
  --candidate stale.hex --output build/check-stale

{"address":32,"pointer":14,"data_byte":1,"fall_in_byte":3}</code></pre>
<p class="small">The stale-register example is a deliberately selected mistake. The other negative control is our previously identified 61-word short-read defect. Neither is claimed as a newly discovered real-device bug.</p></section>
<section><h2>Inspect a recorded transaction</h2><p class="small">The viewer displays a representative trace for each candidate. Every complete 120-case packet is linked below. This page reads saved simulation data; it runs no simulator.</p>
<div class="controls"><label>Candidate<select id="candidate"></select></label><button id="compare">Compare original and repaired short-read traces</button></div>
<p id="outcome" class="outcome"></p><svg id="plot" role="img" aria-label="Recorded SCL, SDA and event pin signals"></svg><label>Recorded-time cursor<input id="cursor" type="range" min="0" max="1000" value="0"></label><p id="readout" class="small" aria-live="polite"></p><p id="case-id" class="small"></p><p class="links"><a id="raw">Raw public-pin CSV</a><a id="case-audit">All 120 decoded case verdicts</a></p></section>
<section><h2>Every candidate and its outcome</h2><div class="scroll"><table><thead><tr><th>Candidate</th><th>Address / pointer / byte / edge</th><th>Words</th><th>Cases matching request</th><th>Result and packet</th></tr></thead><tbody id="runs"></tbody></table></div>
<p class="small">T1 and T2 use the address/register-read structure documented for the Bosch BME280. They are generic trigger checks, not a sensor emulator or native BME280 driver test. T3 and T4 are synthetic boundaries. Event pins rise once; each run ends within the existing 52.416 ms watchdog.</p></section>
<section><h2>Contribution and limits</h2><p>A developer can obtain a reproducible check of a newly configured trigger and the exact firmware image, without editing the simulation fixtures. The raw-wire oracle checks the first qualifying transaction, selected data-bit interval, output behavior and recovery after short reads.</p>
<p>The historical interface trial tied: four correct first recipes and zero repairs for both the command and a capable Python script using this same checker. That result is preserved in the source documentation. This fresh chapter establishes configuration regression and failure detection, not better human debugging, a novel verification algorithm or superiority over independent products.</p>
<p class="small">These are bounded ideal digital RTL histories. No physical silicon, analog timing, arbitrary-bus correctness or selection probability is established.</p>
<p class="links"><a href="report.json">Chapter report</a><a href="audit.json">Independent re-audit</a><a href="requests.json">Declared requests</a><a href="source-manifest.json">Source hashes</a><a href="container-config.json">Actual container configuration</a><a href="viewer.json">Viewer receipt</a><a href="source/LICENSE">Source license</a></p><p class="small">Runtime: <code id="runtime"></code></p></section>
</main><script id="evidence-data" type="application/json">@@DATA@@</script><script>
'use strict';const data=JSON.parse(document.getElementById('evidence-data').textContent),$=id=>document.getElementById(id),NS='http://www.w3.org/2000/svg';let selected;
function el(tag,attrs={},text=''){const node=document.createElementNS(NS,tag);Object.entries(attrs).forEach(([k,v])=>node.setAttribute(k,v));node.textContent=text;return node;}
function draw(){const svg=$('plot'),w=Math.max(290,svg.getBoundingClientRect().width),left=55,right=w-16,end=selected.rows.at(-1)[0],x=t=>left+(right-left)*t/end;svg.replaceChildren();svg.setAttribute('viewBox','0 0 '+w+' 240');for(let i=0;i<5;i++){const t=end*i/4;svg.append(el('line',{x1:x(t),x2:x(t),y1:15,y2:191,stroke:'#dce5e9'}),el('text',{x:x(t),y:220,'text-anchor':i===0?'start':i===4?'end':'middle','font-size':11,fill:'#516979'},t.toFixed(1)+' µs'));}if(selected.expected_window_ps){const[a,b]=selected.expected_window_ps.map(t=>t/1000000);svg.append(el('rect',{x:x(a),y:15,width:Math.max(1,x(b)-x(a)),height:177,fill:'#d6eee4'}));}const fields=[['SCL',1,'#317b9a'],['SDA',2,'#647d8a'],['Event',3,'#af7914']];fields.forEach(([name,index,color],i)=>{const base=55+i*59,y=v=>base-(v?25:0);let v=selected.rows[0][index],d='M '+left+' '+y(v);for(const row of selected.rows){if(row[index]!==v){d+=' H '+x(row[0])+' V '+y(row[index]);v=row[index];}}d+=' H '+right;svg.append(el('text',{x:0,y:base-9,'font-size':12,fill:color},name),el('path',{d,fill:'none',stroke:color,'stroke-width':1.7}));});const t=end*Number($('cursor').value)/1000;let row=selected.rows[0];for(const sample of selected.rows){if(sample[0]>t)break;row=sample;}svg.append(el('line',{x1:x(t),x2:x(t),y1:15,y2:192,stroke:'#15354a','stroke-dasharray':'3 3'}));$('readout').textContent=t.toFixed(3)+' µs after arming · '+fields.map(([n,i])=>n+' = '+row[i]).join(' · ');}
function choose(){selected=data.traces.find(t=>t.run===$('candidate').value);$('cursor').value=0;$('outcome').className='outcome'+(selected.status==='rejected'?' rejected':'');$('outcome').textContent=(selected.status==='qualified'?'Requested behavior observed':'Candidate rejected')+' · '+(selected.failures.length?selected.failures.join(', '):selected.expected_window_ps?'Event rises within the first requested data-bit interval.':'No qualifying second byte exists; the repaired program remains quiet.')+(selected.rises_us.length?' · Event rises at '+selected.rises_us.map(t=>t.toFixed(6)+' µs').join(', '):'');$('case-id').textContent=selected.id;$('raw').href=selected.raw_path;$('case-audit').href='runs/'+selected.run+'/report.json';draw();}
for(const run of data.runs){const o=document.createElement('option');o.value=run.id;o.textContent=run.id;$('candidate').append(o);const tr=document.createElement('tr'),r=run.recipe;for(const value of [run.id,'0x'+r.address.toString(16)+' / 0x'+r.pointer.toString(16)+' / '+r.data_byte+' / '+r.fall_in_byte,run.program_words,run.passed_cases+' / 120']){const td=document.createElement('td');td.textContent=value;tr.append(td);}const td=document.createElement('td'),a=document.createElement('a');a.href='runs/'+run.id+'/report.json';a.textContent=run.status;td.append(a);tr.append(td);$('runs').append(tr);}
$('runtime').textContent=data.runtime_image_id;$('candidate').value='wrong_pointer';$('candidate').onchange=choose;$('cursor').oninput=draw;$('compare').onclick=()=>{$('candidate').value=$('candidate').value==='original_short_read'?'calibration':'original_short_read';choose();};window.addEventListener('resize',draw);choose();
</script></body></html>'''


def render(payload):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    label = {"legacy-v1":"preserved single-engine circuit · legacy-v1", "flex-v2":"two-engine fixed-bank circuit · flex-v2", "flex-v3":"configurable pin routing · flex-v3"}[payload["hardware_profile"]] + " · engine " + str(payload["engine"])
    if payload["hardware_profile"] == "flex-v3":
        label += " · logical P0..P3 → UIO " + ",".join(map(str, payload["pin_mapping"])) + " · writable mask " + str(payload["writable_mask"])
    page = PAGE.replace("@@DATA@@", encoded).replace("@@HARDWARE@@", label)
    if payload["hardware_profile"] != "legacy-v1":
        options = "--hardware-profile " + payload["hardware_profile"] + " --engine " + str(payload["engine"])
        if payload["hardware_profile"] == "flex-v3":
            options += " --pin-mapping " + ",".join(map(str, payload["pin_mapping"])) + " --writable-mask " + str(payload["writable_mask"])
        page = page.replace("--recipe request.json", options + " --recipe request.json")
    return page


def generate(directory):
    directory = Path(directory)
    payload = load_evidence(directory)
    (directory / "index.html").write_text(render(payload))
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    receipt = dict(schema="recipe-preflight-reviewer-view-v1", html_sha256=sha(directory / "index.html"),
        payload_sha256=hashlib.sha256(encoded).hexdigest(), audit_sha256=sha(directory / "audit.json"),
        generator_sha256=sha(__file__), traces=len(payload["traces"]))
    (directory / "viewer.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return receipt
