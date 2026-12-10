#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Re-audit the declared pilot and controls and render a compact evidence page."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.recipe_preflight.audit import audit, ROW_FIELDS


def load(path):
    return json.loads(Path(path).read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def evaluate(pilot, controls):
    tasks = load(ROOT / "experiments/recipe_preflight/adaptation_tasks.json")
    declaration = load(pilot / "declaration.json")
    assert sha(ROOT / "experiments/recipe_preflight/adaptation_tasks.json") == declaration["task_sha256"]
    assert sha(ROOT / "experiments/recipe_preflight/study-plan.md") == declaration["study_plan_sha256"]
    for name, digest in declaration["source_sha256"].items():
        assert sha(ROOT / name) == sha(pilot / "source" / name) == digest, name
    barrier = load(pilot / "first-request-barrier.json")
    result = dict(schema="recipe-preflight-review-v1", source_revision=declaration["source_revision"],
                  runtime_image=declaration["runtime_image"], arms={}, controls={}, equality={})
    audits = {}
    for arm in ("cli", "api"):
        first = load(pilot / arm / "first.json")
        assert sha(pilot / arm / "first.json") == barrier[arm]["sha256"]
        assert (pilot / arm / "first.json").read_bytes() == (pilot / "retained-first" / (arm + ".json")).read_bytes()
        assert first["arm"] == arm and first["schema"] == "recipe-adaptation-first-v1"
        assert [s["task_id"] for s in first["submissions"]] == [t["id"] for t in tasks["tasks"]]
        rows = []
        # Run paths are recorded by operators, then supplied by the coordinator.
        paths = load(pilot / arm / "artifact-paths.json")
        for task, submitted in zip(tasks["tasks"], first["submissions"]):
            tid = task["id"]
            wanted = {k: task["expected_recipe"][k] for k in ("address", "pointer", "data_byte", "fall_in_byte")}
            correct = submitted["recipe"] == wanted and all(type(v) is int for v in submitted["recipe"].values())
            folder = (pilot / arm / paths[tid]).resolve()
            assert folder.is_relative_to((pilot / arm).resolve())
            request = load(pilot / arm / (tid + "-request-01.json"))
            assert request == submitted["recipe"], "first request was not the executed request"
            if arm == "cli":
                outer = folder.parent.parent
                launcher = load(outer / "command.json")
                assert load(outer / "runtime.json")["image_id"] == declaration["runtime_image"]
                assert load(outer / "completion.json")["source_unchanged"] is True
                invocation = load(pilot / arm / (tid + "-attempt-01.invocation.json"))
                started = invocation["started_at_utc"]
                assert invocation["returncode"] == 0
            else:
                invocation = load(pilot / arm / (tid + "-command-01.json"))
                launcher = invocation["command"]
                assert invocation["runtime_image_id"] == declaration["runtime_image"]
                assert invocation["exit_code"] == 0
                started = invocation["started_utc"]
            assert datetime.fromisoformat(started) > datetime.fromisoformat(barrier["retained_at_utc"])
            assert declaration["runtime_image"] in launcher and "--read-only" in launcher
            assert launcher[launcher.index("--network") + 1] == "none"
            assert launcher[launcher.index("--host") + 1].startswith("unix:///")
            observed = audit(folder, wanted)
            assert observed == load(folder / "report.json"), "saved/re-audit mismatch"
            audits[arm, tid] = observed
            rows.append(dict(task_id=tid, first_request_correct=correct,
                             qualified=observed["status"] == "qualified", passed=observed["passed_cases"],
                             total=120, words=observed["program_words"], recipe=wanted,
                             artifact=str(folder), report_sha256=sha(folder / "report.json")))
        # Repair counts are explicit operator disclosures, not guessed from success.
        operator = load(pilot / arm / "operator-summary.json")
        assert type(operator["recipe_repairs"]) is int and operator["recipe_repairs"] >= 0
        result["arms"][arm] = dict(first_correct=sum(x["first_request_correct"] for x in rows),
            qualified_tasks=sum(x["qualified"] for x in rows), tasks=rows,
            recipe_repairs=operator["recipe_repairs"], infrastructure_failures=operator["infrastructure_failures"],
            scope_violations=operator["scope_violations"])
    for task in tasks["tasks"]:
        a, b = audits["cli", task["id"]], audits["api", task["id"]]
        result["equality"][task["id"]] = dict(program_equal=a["program_sha256"] == b["program_sha256"],
            all_120_raw_traces_equal=a["raw_csv_sha256"] == b["raw_csv_sha256"],
            functional_results_equal=a["cases"] == b["cases"])
    example = load(ROOT / "experiments/recipe_preflight/example.json")
    for name in ("calibration", "original-known-defect", "wrong-pointer", "correct-external"):
        folder = controls / ("preflight-" + name + "-01") / "run/result"
        observed = audit(folder, example)
        assert observed == load(folder / "report.json")
        expected_status = "rejected" if name in ("original-known-defect", "wrong-pointer") else "qualified"
        assert observed["status"] == expected_status, "planned control did not discriminate"
        assert (folder / "qualified.hex").exists() == (expected_status == "qualified")
        result["controls"][name] = dict(status=observed["status"], passed=observed["passed_cases"],
            failed=observed["failed_cases"], total=120, artifact=str(folder),
            report_sha256=sha(folder / "report.json"))
    result["comparison"] = "tie" if all(r["first_correct"] == r["qualified_tasks"] == 4 and r["recipe_repairs"] == 0
                                           and r["infrastructure_failures"] == 0 and r["scope_violations"] == []
                                           for r in result["arms"].values()) else "inspect_task_outcomes"
    result["limits"] = ["Two AI operators and four tasks per interface; no human productivity inference.",
        "Both interfaces use our same new qualifier; this is not an independent competing-product comparison.",
        "120 ideal digital histories per recipe; no sensor model, analog or manufactured validation.",
        "Existing compiler/RTL unchanged; known old defect is a control, not a newly discovered bug."]
    return result


def waves(controls):
    result = []
    for name, case_id, title in (
        ("original-known-defect", "lifetime-short_unrelated_stop-h5000000-p0", "Old program fires during an unrelated transaction"),
        ("wrong-pointer", "robust-none-target1-h5000000-p0", "Wrong-register program misses the requested event"),
    ):
        histories = {}
        for label, folder in (("candidate", "preflight-" + name + "-01"), ("repaired", "preflight-calibration-01")):
            base = controls / folder / "run/result"
            rows = [dict(zip(ROW_FIELDS, map(int, row))) for row in csv.reader((base / "raw" / (case_id + ".csv")).open())]
            report = load(base / "report.json")
            entry = next(c for c in report["cases"] if c["id"] == case_id)
            histories[label] = dict(rows=[[r["t_ps"], r["sda"], r["scl"], r["event"]] for r in rows],
                report=entry, report_sha256=sha(base / "report.json"))
        result.append(dict(id=name, title=title, case_id=case_id, **histories))
    return result


HTML = r'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Recipe qualification, evidence review</title><style>
:root{font-family:system-ui,sans-serif;color:#122a39;background:#f3f6f6}body{max-width:1080px;margin:0 auto;padding:36px 24px}h1{font-size:clamp(30px,5vw,48px);line-height:1.08;max-width:760px;letter-spacing:-1.5px;margin:16px 0}h2{font-size:24px}p{line-height:1.6;max-width:850px}.eyebrow{font:700 12px monospace;letter-spacing:1.5px;color:#286959}.lead{font-size:19px;color:#395461}.card{background:white;border:1px solid #d5e1e1;border-radius:14px;padding:24px;margin:22px 0}.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.stat{background:#e6f1ed;padding:18px;border-radius:10px}.stat strong{display:block;font-size:28px}.stat span{font-size:14px}.note{border-left:4px solid #bb8131;padding-left:16px;color:#5e4b2f}.muted{color:#596b76;font-size:14px}table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:12px 8px;text-align:left;border-bottom:1px solid #e1e8eb}pre{overflow:auto;background:#122a39;color:#e3f3ed;padding:18px;border-radius:8px;line-height:1.55}select{font:inherit;padding:9px;max-width:100%;border:1px solid #9eb6bd;border-radius:6px}label{margin-right:14px}svg{width:100%;height:auto;display:block;margin-top:20px;background:#f8fbfc;border-radius:8px}code{font-family:ui-monospace,monospace}details{padding-top:14px}a{color:#006c66}button{font:inherit;padding:8px 12px}@media(max-width:600px){body{padding:22px 14px}.stats{grid-template-columns:1fr}.card{padding:17px}th,td{padding:10px 4px}h1{letter-spacing:-.5px}}
</style><div class="eyebrow">PROGRAMMABLE PROTOCOL EMULATOR / LOCAL DIGITAL EVIDENCE</div>
<h1>Change a register.<br>Check the firmware.</h1>
<p class="lead">Specify the address, register and trigger edge. Get the exact program and an independently checked record of its pin behavior without editing a simulation testbench.</p>
<div class="stats"><div class="stat"><strong>120</strong><span>bus histories checked per request</span></div><div class="stat"><strong>2 / 2</strong><span>deliberately bad candidate controls rejected</span></div><div class="stat"><strong id="score"></strong><span>new recipe tasks qualified across both interfaces</span></div></div>
<section class="card"><h2>A concrete reason to use it</h2><p>A firmware file can compile and still describe the wrong register or retain a transaction that the controller already ended. This command checks the actual instruction image against your requested recipe and retains a failing trace. A rejected candidate receives no <code>qualified.hex</code>.</p>
<pre>python3 tools/qualify_trigger.py \
  --recipe experiments/recipe_preflight/example.json \
  --output build/my-trigger-check</pre><p class="muted">Example: seven-bit address 0x20, register 0x0e, second returned byte, third falling data edge. Local Docker is required. A first runtime build downloads pinned dependencies; simulation runs offline.</p></section>
<section class="card"><h2>See what the check caught</h2><label for="case">Retained control</label><select id="case"></select><p><label><input id="zoom" type="checkbox" checked> Zoom to the decisive edge</label></p><svg id="wave" viewBox="0 0 1000 275" role="img" aria-label="Actual simulated SDA, SCL and event waveforms"></svg><p id="explain"></p><p id="trace" class="muted"></p><p class="muted">These are recorded RTL outputs. The old short-read defect was already known; this is a regression control. Traces do not represent measured hardware.</p></section>
<section class="card"><h2>What happened with fresh adaptations?</h2><table><thead><tr><th>Interface</th><th>Correct first requests</th><th>Qualified tasks</th><th>Recipe repairs</th></tr></thead><tbody id="trial"></tbody></table><p id="verdict" class="note"></p><p>Both paths expose the same new checker. The four tasks cover different addresses, high register pointers, first and second bytes, and first and eighth data edges. Two use the documented BME280 address/register-read shape; no complete sensor or native BME280 driver is simulated.</p><p class="muted">Two fresh AI operators. This pilot measures these task outcomes, not human productivity, debugging speed or superiority over other GitHub projects.</p></section>
<section class="card"><h2>Use the result within its limits</h2><p>Keep the compact autonomous trigger, and make its configuration reusable and checkable. This extension provides a practical setup check. It does not establish that a developer will prefer it to every capable alternative.</p><p>Qualification covers the declared ideal digital histories, two bus rates and three phases. It does not cover all traffic, analog behavior or manufactured silicon. The program is one-shot with the existing 52.416 ms watchdog. Production RTL and the compiler are unchanged.</p><details><summary>Evidence identity and receipts</summary><p id="identity" class="muted"></p><ul>
  <li><a href="report.json">Independent review report</a></li>
  <li><a href="waveforms.json">Recorded waveform excerpts</a></li>
</ul><p class="muted">The prior release remains unchanged. This is a separate development extension. Runtime reuse is recorded; these runs did not rebuild dependencies.</p></details></section>
<script>const data=__DATA__;const cases=__WAVES__;let select=document.getElementById('case');for(const [i,c] of cases.entries()){let o=document.createElement('option');o.value=i;o.textContent=c.title;select.append(o)}
document.getElementById('score').textContent=Object.values(data.arms).reduce((n,a)=>n+a.qualified_tasks,0)+' / 8';
for(const [k,a] of Object.entries(data.arms)){let tr=document.createElement('tr');for(const v of [k==='cli'?'Packaged command':'Capable Python script',a.first_correct+' / 4',a.qualified_tasks+' / 4',a.recipe_repairs]){let td=document.createElement('td');td.textContent=v;tr.append(td)}document.getElementById('trial').append(tr)}
document.getElementById('verdict').textContent=data.comparison==='tie'?'Tie: both interfaces succeeded on every task without recipe repairs. This supports reusable configuration, but provides no comparative correctness advantage.':'Inspect the retained task outcomes in the report; no automatic superiority claim is made.';
document.getElementById('identity').textContent='Execution source: '+data.source_revision+', Runtime: '+data.runtime_image;
const ns='http://www.w3.org/2000/svg';function el(tag,attrs,text){let e=document.createElementNS(ns,tag);for(let [k,v]of Object.entries(attrs))e.setAttribute(k,v);if(text!==undefined)e.textContent=text;return e}
function draw(){let c=cases[+select.value],svg=document.getElementById('wave');svg.replaceChildren();let a=c.candidate,b=c.repaired;let key=a.report.event_rises_ps[0]??a.report.expected_window_ps[0];let zoom=document.getElementById('zoom').checked;let lo=zoom?Math.max(0,key-45000000):0,hi=zoom?key+65000000:a.rows.at(-1)[0];let x=t=>160+810*(t-lo)/(hi-lo);
for(let i=0;i<6;i++){let t=lo+(hi-lo)*i/5;svg.append(el('line',{x1:x(t),x2:x(t),y1:25,y2:235,stroke:'#dce5e8'}));svg.append(el('text',{x:x(t),y:257,fill:'#5b6a72','font-size':12,'text-anchor':'middle'},(t/1e6).toFixed(1)+' µs'))}
let lines=[['SDA',a.rows,1,'#72838b'],['SCL',a.rows,2,'#72838b'],['Candidate P2',a.rows,3,'#bb4c3e'],['Repaired P2',b.rows,3,'#18765e']];for(let [i,[label,rows,col,color]]of lines.entries()){let base=60+i*52,points=[],prior=rows[0][col];for(let r of rows){if(r[0]<=lo)prior=r[col]}points.push(x(lo)+','+(base-prior*20));for(let r of rows){if(r[0]>lo&&r[0]<hi){points.push(x(r[0])+','+(base-prior*20));prior=r[col];points.push(x(r[0])+','+(base-prior*20))}}points.push(x(hi)+','+(base-prior*20));svg.append(el('text',{x:14,y:base-5,'font-size':14,fill:color},label));svg.append(el('polyline',{points:points.join(' '),fill:'none',stroke:color,'stroke-width':2}))}
let window=a.report.expected_window_ps;if(window){svg.append(el('rect',{x:x(window[0]),y:25,width:x(window[1])-x(window[0]),height:210,fill:'#e5b54c',opacity:.17}));}
document.getElementById('explain').textContent=c.id==='original-known-defect'?'The controller NACKed the first data byte and ended the read. The old program kept counting into traffic for another address and raised P2. The requested second-byte event never occurred; the repaired program remains quiet.':'The requested register was 0x0e, but the candidate was compiled for 0x0f. It misses the highlighted required event window. The correctly compiled program raises P2 inside that window.';
document.getElementById('trace').textContent='Case: '+c.case_id+', Candidate: '+a.report.status+', Repaired: '+b.report.status;}
select.addEventListener('change',draw);document.getElementById('zoom').addEventListener('change',draw);draw();</script></html>'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot", type=Path, required=True)
    p.add_argument("--controls", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    report, trace = evaluate(a.pilot.resolve(), a.controls.resolve()), waves(a.controls.resolve())
    report["reviewer_sha256"] = sha(__file__)
    a.output.mkdir(parents=True, exist_ok=False)
    for name, value in (("report.json", report), ("waveforms.json", trace)):
        (a.output / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    render = lambda value: json.dumps(value).replace("<", "\\u003c")
    (a.output / "index.html").write_text(HTML.replace("__DATA__", render(report)).replace("__WAVES__", render(trace)))
    print(json.dumps(dict(comparison=report["comparison"], output=str(a.output.resolve()))))


if __name__ == "__main__":
    main()
