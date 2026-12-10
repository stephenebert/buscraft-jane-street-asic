#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a self-contained reviewer view from completed, audited pin evidence.

This does not simulate or modify the recorded experiment. A new output HTML
path is required; existing files are never overwritten. All plotted values
are selected directly from observations.json, bound to its passing audit.
"""
import argparse
import hashlib
import html
import json
import os
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Repeat a missed input during normal traffic</title>
<style>
:root{color-scheme:light;--ink:#182c40;--muted:#526577;--line:#d7e2e7;--paper:#f3f6f6;--teal:#087b70;--red:#b74738;--gold:#a56a00;--blue:#2468a4}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}main{max-width:1280px;margin:auto;padding:42px 30px 60px}.eyebrow{font-size:12px;letter-spacing:.13em;text-transform:uppercase;color:var(--teal);font-weight:750}h1{font-size:clamp(30px,4.2vw,52px);line-height:1.1;letter-spacing:-.035em;max-width:960px;margin:14px 0 18px}h2{font-size:24px;line-height:1.2;margin:0 0 10px}h3{font-size:18px;margin:0}.intro{max-width:900px;font-size:19px;color:var(--muted);margin:0 0 25px}.chips{display:flex;gap:10px;flex-wrap:wrap}.chip{padding:7px 12px;border:1px solid #bed1ce;border-radius:8px;background:#edf8f4;color:#17685e;font-size:13px;font-weight:650}.scope{font-size:14px;color:var(--muted);margin-top:12px;max-width:1050px}.explain{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:30px 0}.box{background:white;border:1px solid var(--line);border-radius:13px;padding:22px}.box p{margin:9px 0 0;color:var(--muted);font-size:15px}.step{font-weight:750;font-size:12px;color:var(--teal);letter-spacing:.06em;text-transform:uppercase;margin-bottom:8px}.workspace{background:white;border:1px solid var(--line);border-radius:16px;padding:25px;margin:25px 0}.heading{display:flex;justify-content:space-between;gap:24px;align-items:flex-start}.heading p{margin:0;color:var(--muted);font-size:14px;max-width:550px}.controls{display:flex;gap:8px;flex-wrap:wrap;margin:20px 0 10px}button{font:inherit;font-size:14px;background:#f1f5f7;border:1px solid #bacbd6;border-radius:7px;padding:8px 14px;cursor:pointer;color:var(--ink)}button.active{background:#174c65;border-color:#174c65;color:white}button:focus-visible,input:focus-visible{outline:3px solid #dca644;outline-offset:3px}.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin:12px 0}.dot{width:9px;height:9px;display:inline-block;border-radius:50%;margin-right:5px}.trace{border-top:1px solid var(--line);padding-top:17px;margin-top:15px}.tracehead{display:flex;justify-content:space-between;align-items:center;gap:20px}.badge{font-weight:750;font-size:17px;white-space:nowrap}.old .badge{color:var(--red)}.fixed .badge{color:var(--teal)}.sub{font-size:13px;color:var(--muted);margin:3px 0 0}.plot-scroll{overflow-x:auto;overscroll-behavior-x:contain}svg{width:100%;min-width:260px;height:220px;display:block;touch-action:none}.cursorbar{display:flex;gap:14px;align-items:center;font-size:13px;color:var(--muted);margin:7px 0 0}input[type=range]{flex:1;accent-color:#174c65;min-width:80px}.readout{font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;padding:8px 10px;background:#f2f5f6;border-radius:6px;min-height:34px}.events{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-top:20px}.events ol{padding-left:21px;margin:8px 0;font-size:14px}.events li{margin:6px 0}.events time{color:var(--muted);font:12px ui-monospace,SFMono-Regular,Consolas,monospace}.callout{background:#edf7f3;border-left:4px solid #328b73;border-radius:5px;padding:16px 20px;margin:24px 0}.callout strong{display:block}.callout p{margin:5px 0 0;color:#375e54;font-size:15px}details{background:white;border:1px solid var(--line);border-radius:12px;margin:20px 0;padding:18px 22px}summary{font-weight:700;cursor:pointer}.tablewrap{overflow:auto;margin-top:16px}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;border-bottom:1px solid #e2e9ed;padding:9px 11px;white-space:nowrap}th{color:var(--muted);font-size:12px}td.num{text-align:center}.pass{color:var(--teal);font-weight:700}.limits{color:var(--muted);font-size:14px;max-width:1100px}.provenance{font-size:12px;color:var(--muted);overflow-wrap:anywhere}.provenance code{font-size:11px}.provenance a{color:#245e83}footer{padding-top:10px}.negative{background:#fff8ed;border-color:#ebd7af}.mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}
@media(max-width:760px){main{padding:25px 15px}.explain,.events{grid-template-columns:1fr}.workspace{padding:16px}.heading{display:block}.heading p{margin-top:10px}.tracehead{align-items:flex-start}.badge{font-size:14px}.cursorbar{flex-wrap:wrap}.box{padding:18px}}
</style></head><body><main>
<div class="eyebrow">Programmable ASIC, recorded digital experiment</div>
<h1>Repeat a missed input during normal traffic</h1>
<p class="intro">The chip watches an I2C read and creates one input edge at the critical moment. An authentic old Linux interrupt handler loses that event. The complete upstream repair delivers it.</p>
<div class="chips"><span class="chip">36 required outcomes reproduced</span><span class="chip">136 register reads decoded independently</span><span class="chip">No host commands after arming</span></div>
<p class="scope"><strong>What was executed:</strong> the actual ASIC RTL, unchanged native C handler excerpts, and a separate behavioral MCP23017 peripheral. These are simulated digital signals, not a physical board recording.</p>
<section class="explain" aria-label="How the demonstration works">
<div class="box"><div class="step">1. Our chip</div><h3>Place an input edge</h3><p>A 57-word program recognizes device address 0x20 and the INTF register read. During Port B’s byte, it raises GPA0. It does not drive SDA, SCL or IRQ, pause the transaction, or ask the host what to do.</p></div>
<div class="box"><div class="step">2. Modeled peripheral</div><h3>Keep ordinary device effects</h3><p>The separate MCP23017 model captures the new input and asserts its active-low IRQ. Reading INTCAPA later clears that pending interrupt. The chip is a stimulus generator beside this device.</p></div>
<div class="box"><div class="step">3. Authentic driver source</div><h3>Expose a destructive read</h3><p>Both handlers first read a zero Port A interrupt flag. The old handler continues to read and clear the new event. The complete fix returns early, preserving the IRQ for a second service that reports it.</p></div>
</section>
<section class="workspace" aria-labelledby="signals-heading">
<div class="heading"><div><h2 id="signals-heading">The same event. Two outcomes.</h2><p>Both traces start at ASIC arming. 100 kHz data clocks; fixed controller setup intervals at byte boundaries. Active-low IRQ: <strong>0 means pending</strong>.</p></div><p>Every step below comes from recorded public pins. Vertical markers come from those pin edges or actual native-handler messages. Move the cursor to inspect both traces at the same elapsed time.</p></div>
<div class="controls" aria-label="Waveform view"><button data-view="race" class="active">How the event is lost</button><button data-view="input">Zoom into the input</button><button data-view="full">Full handler sessions</button></div>
<div class="legend"><span><i class="dot" style="background:#ad7200"></i>ASIC input edge</span><span><i class="dot" style="background:#b74738"></i>IRQ cleared by a read</span><span><i class="dot" style="background:#586f83"></i>First handler return</span><span><i class="dot" style="background:#087b70"></i>Child notification</span></div>
<div class="trace old"><div class="tracehead"><div><h3>Old handler</h3><p class="sub">Reads INTCAPA after a zero INTF result; clears the new interrupt</p></div><div class="badge">0 notifications</div></div><div class="plot-scroll"><svg id="old-plot" viewBox="0 0 400 220" role="img" aria-label="Recorded old-handler SCL, SDA, GPA0 and active-low IRQ waveforms"></svg></div><div id="old-readout" class="readout"></div></div>
<div class="trace fixed"><div class="tracehead"><div><h3>Complete upstream fix</h3><p class="sub">Returns after zero INTF; pending IRQ causes a second service</p></div><div class="badge">1 notification</div></div><div class="plot-scroll"><svg id="fixed-plot" viewBox="0 0 400 220" role="img" aria-label="Recorded fixed-handler SCL, SDA, GPA0 and active-low IRQ waveforms"></svg></div><div id="fixed-readout" class="readout"></div></div>
<div class="cursorbar"><label for="cursor">Shared cursor</label><input id="cursor" type="range" min="0" max="1000" value="500"><output id="cursor-time"></output></div>
<div class="events"><div><h3>Old-handler chronology</h3><ol id="old-events"></ol></div><div><h3>Fixed-handler chronology</h3><ol id="fixed-events"></ol></div></div>
</section>
<div class="callout"><strong>The practical contribution demonstrated here</strong><p>Load a small program once, then recreate a source-grounded driver race during ordinary bus traffic. The device replies and native handler outcomes are tied to independently decoded pin evidence. No debugger-added clock stretch is needed.</p></div>
<details><summary>All 36 cases, including negative controls and the incomplete repair</summary><p class="limits">“Reproduced” means the predefined outcome was observed, including the old lost event and the intermediate repair’s retained mutex. It does not mean every tested driver was correct. The two controller rates are 100 kHz and approximately 384.6 kHz; each is checked at two digital clock alignments.</p><div class="tablewrap"><table><thead><tr><th>Handler</th><th>Input timing</th><th>Data clock</th><th>Phase</th><th>Notifications</th><th>IRQ pending</th><th>Mutex held</th><th>Outcome</th></tr></thead><tbody id="case-rows"></tbody></table></div></details>
<details><summary>What this evidence does and does not establish</summary><p class="limits">The 36-case pin and native-source gate passed. Six deliberately corrupted evidence variants were rejected by the independent auditor. The peripheral is a bounded digital model with preconfigured GPIO interrupt behavior and an explicit initial capture value. The native harness supplies a shared-IRQ service opportunity and controlled scheduling; it is not a full Linux kernel. Model IRQ propagation is ideal, not a measured analog delay.</p><p class="limits">This demonstrates a useful autonomous application of the existing chip. It does not show a new bug, physical silicon operation, an on-chip MCP23017 implementation, universal uniqueness, faster debugging, or an advantage over capable ordinary FPGA/PIO stimulus tools.</p></details>
<footer class="provenance"><strong>Evidence provenance</strong><p>This page is self-contained. Its waveforms are selected from the completed run; no signals or scenes were invented for the visualization.</p><p>Observation SHA-256: <code>@@OBS_SHA@@</code><br>Independent audit SHA-256: <code>@@AUDIT_SHA@@</code><br>Embedded evidence SHA-256: <code>@@DATA_SHA@@</code></p><ul>
  <li><a href="@@OBS_LINK@@">Original observations</a></li>
  <li><a href="@@AUDIT_LINK@@">Independent audit</a></li>
  <li><a href="@@PLAN_LINK@@">Frozen experiment plan</a></li>
</ul></footer>
</main><script type="application/json" id="evidence-data">@@DATA@@</script><script>
'use strict';
const data=JSON.parse(document.getElementById('evidence-data').textContent);
const colors={scl:'#3a76a3',sda:'#617284',gpa0:'#ad7200',irq_n:'#087b70'};
const names={scl:'SCL',sda:'SDA',gpa0:'GPA0',irq_n:'IRQ_n'};
const labelMap={old:'Old',race_fix:'Intermediate repair',complete_fix:'Complete fix'};
const conditionMap={no_event:'No input event',before_handler:'Before handler',during_intfb:'During INTFB'};
let view='race',cursorFraction=.5;
const svgNS='http://www.w3.org/2000/svg';
function el(tag,attrs={},text=''){const node=document.createElementNS(svgNS,tag);for(const[k,v]of Object.entries(attrs))node.setAttribute(k,v);if(text)node.textContent=text;return node;}
function at(c,t){let found=c.rows[0];for(const r of c.rows){if(r.t>t)break;found=r;}return found;}
function bounds(){const event=data.selected[0].markers.find(m=>m.kind==='event').t;const clear=data.selected[0].markers.find(m=>m.kind==='clear').t;if(view==='input')return[event-65000,event+75000];if(view==='race')return[event-55000,clear+100000];return[0,Math.max(...data.selected.map(c=>c.end))];}
function fmt(t){return(t/1000).toFixed(2)+' µs';}
function draw(c,key){const svg=document.getElementById(key+'-plot');svg.replaceChildren();const[lo,hi]=bounds();const width=Math.max(260,svg.getBoundingClientRect().width);svg.setAttribute('viewBox','0 0 '+width+' 220');const L=56,R=width-12,W=R-L;const x=t=>L+(t-lo)/(hi-lo)*W;const cursor=lo+(hi-lo)*cursorFraction;const stop=Math.min(hi,c.end);
 const ticks=width<500?2:5;for(let i=0;i<=ticks;i++){const t=lo+(hi-lo)*i/ticks;svg.append(el('line',{x1:x(t),x2:x(t),y1:15,y2:184,stroke:'#dfe7ec','stroke-width':1}),el('text',{x:x(t),y:208,'text-anchor':i===0?'start':i===ticks?'end':'middle',fill:'#6a7b89','font-size':10},fmt(t)));}
 const fields=['scl','sda','gpa0','irq_n'];for(let i=0;i<fields.length;i++){const f=fields[i],base=43+i*43,y=v=>base-(v?23:0);svg.append(el('text',{x:0,y:base-7,fill:colors[f],'font-size':12,'font-weight':650},names[f]),el('line',{x1:L,x2:R,y1:base,y2:base,stroke:'#edf1f4'}));let previous=at(c,lo)[f],d='M '+x(lo)+' '+y(previous);for(const r of c.rows){if(r.t<=lo||r.t>stop)continue;if(r[f]!==previous){d+=' H '+x(r.t)+' V '+y(r[f]);previous=r[f];}}d+=' H '+x(stop);svg.append(el('path',{d,fill:'none',stroke:colors[f],'stroke-width':1.8,'vector-effect':'non-scaling-stroke'}));}
 if(c.end<hi){const left=Math.max(L,x(c.end));svg.append(el('rect',{x:left,y:15,width:R-left,height:169,fill:'#f0f2f3',opacity:.93}),el('text',{x:R-4,y:101,'text-anchor':'end',fill:'#697b88','font-size':10},'Recording ended'));}
 for(const m of c.markers){if(m.t<lo||m.t>hi)continue;const line=el('line',{x1:x(m.t),x2:x(m.t),y1:9,y2:184,stroke:m.color,'stroke-width':1.6,'stroke-dasharray':'4 4'});line.append(el('title',{},m.label+', '+fmt(m.t)));svg.append(line,el('circle',{cx:x(m.t),cy:9,r:3.7,fill:m.color}));}
 svg.append(el('line',{x1:x(cursor),x2:x(cursor),y1:15,y2:184,stroke:'#172d43','stroke-width':1,'stroke-dasharray':'2 3'}));
 const values=at(c,cursor);document.getElementById(key+'-readout').textContent=cursor>c.end?'Recording ended; no later pin values are claimed.':fields.map(f=>names[f]+' = '+values[f]).join('     ')+'     '+(values.irq_n===0?'IRQ pending':'IRQ inactive');
 svg.onpointermove=e=>{if(e.buttons!==1&&e.pointerType==='touch')return;const rect=svg.getBoundingClientRect(),pixel=(e.clientX-rect.left)*width/rect.width;cursorFraction=Math.max(0,Math.min(1,(pixel-L)/W));document.getElementById('cursor').value=Math.round(cursorFraction*1000);render();};
}
function render(){draw(data.selected[0],'old');draw(data.selected[1],'fixed');const[a,b]=bounds();document.getElementById('cursor-time').textContent=fmt(a+(b-a)*cursorFraction)+' after arming';}
for(const button of document.querySelectorAll('button[data-view]'))button.onclick=()=>{view=button.dataset.view;for(const b of document.querySelectorAll('button[data-view]'))b.classList.toggle('active',b===button);cursorFraction=.5;document.getElementById('cursor').value=500;render();};
document.getElementById('cursor').oninput=e=>{cursorFraction=Number(e.target.value)/1000;render();};
for(const[c,key]of[[data.selected[0],'old'],[data.selected[1],'fixed']]){for(const m of c.markers){const li=document.createElement('li');li.append(document.createTextNode(m.label+' '));const t=document.createElement('time');t.textContent=fmt(m.t);li.append(t);document.getElementById(key+'-events').append(li);}}
for(const row of data.cases){const tr=document.createElement('tr');const values=[labelMap[row.variant],conditionMap[row.condition],row.half_period_clocks===100?'100 kHz':'384.6 kHz',row.phase_ns+' ns',row.delivered,row.final_irq,row.final_lock,'Reproduced'];for(let i=0;i<values.length;i++){const td=document.createElement('td');td.textContent=values[i];if(i>=4&&i<=6)td.className='num';if(i===7)td.className='pass';tr.append(td);}document.getElementById('case-rows').append(tr);}
window.addEventListener('resize',render);
render();
</script></body></html>'''


def markers(case):
    origin = case["armed_ps"]
    result = []
    for before, after in zip(case["pin_rows"], case["pin_rows"][1:]):
        if before["gpa0"] == 0 and after["gpa0"] == 1:
            result.append(dict(t=(after["t_ps"] - origin) / 1000, kind="event",
                label="ASIC raises GPA0 during INTFB", color="#ad7200"))
        if before["irq_n"] == 0 and after["irq_n"] == 1:
            result.append(dict(t=(after["t_ps"] - origin) / 1000, kind="clear",
                label="INTCAPA read clears pending IRQ", color="#b74738"))
    for row in case["native_ipc"]:
        message = row["payload"]
        if row["direction"] != "request" or not isinstance(message, dict):
            continue
        if message["kind"] == "return" and message["invocation"] == 1:
            result.append(dict(t=(row["t_ps"] - origin) / 1000, kind="return",
                label="First handler returns", color="#586f83"))
        elif message["kind"] == "notification":
            result.append(dict(t=(row["t_ps"] - origin) / 1000, kind="notification",
                label="Second service delivers one child notification", color="#087b70"))
    return sorted(result, key=lambda row: row["t"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    run, output = args.run.resolve(strict=True), args.output.resolve()
    if output.exists():
        parser.error("Output already exists; choose a new HTML path")
    observation_bytes = (run / "observations.json").read_bytes()
    audit_bytes = (run / "audit.json").read_bytes()
    observations, audit = json.loads(observation_bytes), json.loads(audit_bytes)
    if not audit.get("passed") or audit.get("cases") != 36 or len(observations) != 36:
        raise ValueError("Viewer requires the complete passing 36-case audit")
    if audit["artifacts"]["observations.json"] != digest(observation_bytes):
        raise ValueError("Observation bytes do not match the independent audit")
    if len(audit["results"]) != 36:
        raise ValueError("Missing audited case results")
    selected = []
    for variant in ("old", "complete_fix"):
        matches = [case for case in observations if case["spec"]["variant"] == variant
            and case["spec"]["condition"] == "during_intfb"
            and case["spec"]["half_period_clocks"] == 100
            and case["spec"]["phase_ns"] == 0]
        if len(matches) != 1:
            raise ValueError("Expected one selected case: " + variant)
        case = matches[0]
        expected = 0 if variant == "old" else 1
        if case["native_final"]["delivered"] != expected:
            raise ValueError("Selected outcomes disagree with the presentation")
        origin = case["armed_ps"]
        selected.append(dict(id=case["spec"]["id"], variant=variant,
            end=(case["end_ps"] - origin) / 1000,
            rows=[dict(t=(row["t_ps"] - origin) / 1000,
                       **{field: row[field] for field in ("scl", "sda", "gpa0", "irq_n")})
                  for row in case["pin_rows"]], markers=markers(case),
            native_final=case["native_final"]))
    payload = dict(schema="mcp23017-autonomous-viewer-v1", time_unit="ns_after_arming",
                   cases=audit["results"], selected=selected,
                   observations_sha256=digest(observation_bytes), audit_sha256=digest(audit_bytes))
    raw_data = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    substitutions = {
        "DATA": raw_data, "OBS_SHA": digest(observation_bytes),
        "AUDIT_SHA": digest(audit_bytes), "DATA_SHA": digest(raw_data.encode()),
        "OBS_LINK": html.escape(os.path.relpath(run / "observations.json", output.parent), quote=True),
        "AUDIT_LINK": html.escape(os.path.relpath(run / "audit.json", output.parent), quote=True),
        "PLAN_LINK": html.escape(os.path.relpath(run / "plan.json", output.parent), quote=True),
    }
    page = PAGE
    for name, value in substitutions.items():
        page = page.replace("@@" + name + "@@", value)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(page)
    print(json.dumps(dict(output=str(output), html_sha256=digest(output.read_bytes()),
        embedded_data_sha256=digest(raw_data.encode()), cases=len(payload["cases"]),
        selected_pin_rows=sum(len(case["rows"]) for case in selected),
        observations_sha256=digest(observation_bytes), audit_sha256=digest(audit_bytes))))


if __name__ == "__main__":
    main()
