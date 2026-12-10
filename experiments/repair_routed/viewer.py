# SPDX-License-Identifier: Apache-2.0
"""Small static evidence page, generated only from independent audit results."""
from html import escape
import json
from pathlib import Path


def html(report):
    headline='The repaired firmware also runs on the routed circuit.' if report['status']=='passed' else 'The routed replay did not meet its acceptance criteria.'
    rows=[]
    for name,cases in report['cases'].items():
        passed=sum(c['status']=='qualified' for c in cases)
        rows.append(f'<tr><td>{escape(name)}</td><td>{passed}/{len(cases)}</td><td>{len(cases)-passed}</td></tr>')
    failed=[c for c in report['cases']['original_control-routed'] if c['status']=='rejected']
    example=''
    if failed:
        case=failed[0]
        raw='original_control-routed/raw/'+case['id']+'.csv'
        repair='repaired-routed/raw/'+case['id']+'.csv'
        example=f'''<section><h2>Known defect retained as a control</h2>
        <p><code>{escape(case['id'])}</code>: {escape(', '.join(case['requirement_failures']))}.</p>
        <ul>
  <li><a href="{raw}">Original-program raw pins</a></li>
  <li><a href="{repair}">Repaired-program raw pins</a></li>
</ul>
        <p>This is the previously found short-read defect, not a new discovery.</p></section>'''
    limits=''.join('<li>'+escape(x)+'</li>' for x in report['limits'])
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Current firmware on the routed circuit</title><style>
body{{font:17px/1.55 system-ui,sans-serif;margin:0;background:#f3f5f8;color:#17223a}}main{{max-width:1000px;margin:auto;padding:42px 24px}}
h1{{line-height:1.12;font-size:42px}}h2{{font-size:23px}}section{{background:white;padding:22px;margin:20px 0;border-radius:12px}}
a{{color:#164dab}}table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:12px 10px;border-bottom:1px solid #dde2eb}}
code{{overflow-wrap:anywhere;font-size:.86em}}.metric{{font-size:30px;font-weight:700}}.tag{{font-size:13px;font-weight:700;letter-spacing:.07em;text-transform:uppercase}}</style>
<main><p><a href="../index.html">Reviewer overview</a></p><p class="tag">Functional circuit replay, no SDF, no hardware measurement</p>
<h1>{headline}</h1>
<p>The exact October CMOS5L netlist loads the current 64-word MCP23017 trigger through its public interface. The unchanged RTL runs the same histories as a fresh reference.</p>
<section><span class="metric">{report['repaired_routed_passed']}/120</span> repaired routed cases qualify /
<span class="metric">{report['cases_executed']}</span> total executions
<p>Raw RTL and routed traces byte-identical: <strong>{str(report['rtl_routed_traces_identical']).lower()}</strong>.</p>
<table><thead><tr><th>Program and circuit</th><th>Cases qualifying</th><th>Cases rejected</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>The original control is expected to fail. Its rejection verifies that a known firmware error remains observable through the mapped circuit.</p></section>
{example}<section><h2>What was actually compiled</h2><p>For routed runs: three pinned IHP cell models, the exact routed netlist, and the public-pin wrapper. Behavioral RTL is compiled only for separate reference runs.</p>
<p>Netlist SHA-256: <code>{report['physical_binding']['netlist_sha256']}</code></p>
<ul>
  <li><a href="report.json">Complete audit and case results</a></li>
  <li><a href="physical-binding.json">Physical/source binding</a></li>
  <li><a href="source-manifest.json">Source hashes</a></li>
  <li><a href="repaired-routed/commands.json">Routed compile commands</a></li>
  <li><a href="physical/physical-audit.json">Existing physical audit</a></li>
  <li><a href="physical/LICENSE-IHP">IHP model license</a></li>
</ul></section>
<section><h2>Evidence limits</h2><ul>{limits}</ul></section></main></html>'''


def render(report,directory):
    Path(directory,'index.html').write_text(html(report))
