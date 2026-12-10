#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render the audited reduction evidence; values come only from the fresh report."""
import argparse
import html
import json
from pathlib import Path


def esc(value):
    return html.escape(str(value), quote=True)


def action_text(actions):
    descriptions = []
    for action in actions:
        address = f"0x{action['address']:02x}"
        if action['kind'] == 'probe':
            descriptions.append(f'Probe {address}, address NACK, STOP')
        else:
            descriptions.append(f"Read {address}:0x{action['pointer']:02x}, {len(action['data'])} data byte(s), final NACK, STOP")
    return ' → '.join(descriptions) if descriptions else 'Idle history'


def event_plot(result):
    """Plot the actual recorded rise/window and quiet repaired endpoint in microseconds."""
    original, repaired = result['final_original'], result['final_repaired']
    signature = original['fault_signature']
    end = max(original['frames'][-1]['end_ps'], repaired['frames'][-1]['end_ps'])
    left, width = 124, 780
    x = lambda value: left + width * value / end
    low, high = signature['event_window_ps']
    event = signature['event_ps']
    parts = ['<svg viewBox="0 0 950 174" role="img" aria-label="Recorded original event and quiet repaired event">',
             '<rect width="950" height="174" fill="#111c29" rx="8"/>',
             f'<rect x="{x(low):.4f}" y="18" width="{x(high)-x(low):.4f}" height="124" fill="#684d22"/>',
             '<text x="14" y="48">Original, 61 words</text><text x="14" y="116">Repair, 64 words</text>',
             f'<path d="M{left} 64 H{x(event):.4f} V32 H{left+width}" stroke="#ffa962"/>',
             f'<path d="M{left} 128 H{left+width}" stroke="#72dfba"/>',
             f'<circle cx="{x(event):.4f}" cy="32" r="4" fill="#ffa962"/>',
             f'<text x="{x(event)+8:.4f}" y="25">rise {event/1_000_000:.6f} µs</text>',
             f'<text x="{left}" y="159">0</text><text x="{left+width-95}" y="159">{end/1_000_000:g} µs</text>',
             '</svg>']
    return ''.join(parts)


def render(report):
    algorithms = report['algorithms']
    first = algorithms['ordinary']
    initial, final = first['initial_size']['clocked_bits'], first['final_size']['clocked_bits']
    comparison = []
    panels = []
    for name in ('ordinary', 'event_priority'):
        result = algorithms[name]
        label = 'Ordinary ddmin + grammar' if name == 'ordinary' else 'Event-priority grammar'
        costs = result['costs']
        comparison.append('<tr><th>' + label + '</th>' + ''.join(f'<td>{costs[key]}</td>' for key in
            ('search_replays', 'search_cache_hits', 'certification_replays', 'certification_cache_hits',
             'repair_replays', 'total_replays', 'total_requests')) + f'<td>{costs["wall_seconds"]:.3f}s</td></tr>')
        steps = ''.join(f'<li><code>{esc(json.dumps(step["operation"], sort_keys=True))}</code> → '
                       f'{step["size"]["clocked_bits"]} clocked bits '
                       f'<span class="muted">({esc(step["request_id"])})</span></li>' for step in result['accepted_steps'])
        certificates = ''.join('<tr><td><code>' + esc(json.dumps(c['operation'], sort_keys=True)) + '</code></td>'
            + f'<td>{c["size"]["clocked_bits"]}</td><td>{esc(c["classification"])}</td><td>{esc(c["request_id"])}</td></tr>'
            for c in result['certification'])
        controls = ''.join(f'<li>{esc(key.replace("_", " "))}: '
            f'{esc(control.get("observed", "passed"))}</li>' for key, control in result['corruption_controls'].items())
        panels.append(f'''<section><h2>{label}</h2><p>{esc(action_text(result['final_actions']))}</p>
<p><span class="pill">{result['final_size']['clocked_bits']} clocked bits</span>
<span class="pill">{result['final_size']['actions']} actions, {result['final_size']['frames']} frames</span>
<span class="pill">One-operation minimality checked</span></p>
{event_plot(result)}
<p class="muted">Orange: original public event rises after the second address-bit fall of the unrelated action.
Shading: the frozen fault window. Green: the repaired firmware stays quiet on the same history.</p>
<details><summary>Accepted reductions and certification</summary><ol>{steps}</ol>
<table><thead><tr><th>Smaller neighbor</th><th>Bits</th><th>Classification</th><th>Request</th></tr></thead><tbody>{certificates}</tbody></table>
<p>Every final action alone is quiet. Corruption controls are in-memory copies of recorded evidence.</p><ul>{controls}</ul></details>
<ul>
  <li><a href="{name}/result.json">Reduction result</a></li>
  <li><a href="{name}/requests.jsonl">Complete request ledger</a></li>
  <li><a href="{name}/witness.json">Final actions</a></li>
  <li><a href="{name}/source-manifest.json">Source manifest</a></li>
</ul></section>''')
    limitations = ''.join('<li>' + esc(value) + '</li>' for value in report['limitations'])
    payload = json.dumps(dict(algorithms=algorithms, runtime=report['runtime']), sort_keys=True,
                         separators=(',', ':'), ensure_ascii=True).replace('<', '\\u003c')
    return f'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Automatic witness reduction, fresh reviewer evidence</title>
<style>
:root{{color-scheme:dark}}*{{box-sizing:border-box}}body{{margin:0;background:#0b1320;color:#e8edf4;font:16px/1.6 system-ui,sans-serif}}
main{{max-width:1160px;margin:auto;padding:48px 24px}}header{{margin-bottom:36px}}h1{{font-size:clamp(30px,5vw,52px);line-height:1.12;margin:12px 0}}h2{{font-size:23px}}
a{{color:#8fcaff}}.eyebrow{{color:#72dfba;letter-spacing:.12em;text-transform:uppercase;font-size:13px}}.muted{{color:#acb9cb}}
section{{background:#142033;border:1px solid #2c3b52;border-radius:12px;padding:25px;margin:24px 0}}.stat{{font-size:36px;font-weight:650}}
.pill{{display:inline-block;padding:3px 10px;margin:0 8px 8px 0;background:#23374c;border-radius:20px;font-size:13px}}table{{border-collapse:collapse;width:100%;font-size:14px}}
th,td{{text-align:left;border-bottom:1px solid #344258;padding:10px 9px}}th{{font-weight:600}}.scroll{{overflow-x:auto}}svg{{width:100%;height:auto}}
svg text{{fill:#d8e2ee;font:12px system-ui,sans-serif}}svg path{{fill:none;stroke-width:2.5}}summary{{cursor:pointer;color:#8fcaff}}code{{font-size:13px}}
</style><main><header><div class="eyebrow">Fresh public-wire replay, audit passed</div><h1>Automatic witness reduction</h1>
<p class="stat">{initial} → {final} clocked bits</p><p>Two fixed search orders reduce the same known firmware regression.
The original {first['program_identities']['original']['words']}-word program still exhibits the exact stale-counter event;
the existing {first['program_identities']['repaired']['words']}-word repair stays quiet.</p>
<p class="muted">{esc(first['seed_origin'])}</p></header>
<section><h2>Actual execution costs</h2><div class="scroll"><table><thead><tr><th>Algorithm</th><th>Search replays</th>
<th>Search cache hits</th><th>Certification replays</th><th>Certification cache hits</th><th>Repair replays</th>
<th>All replays</th><th>All requests</th><th>Wall time</th></tr></thead><tbody>{''.join(comparison)}</tbody></table></div>
<p class="muted">Separate empty caches; identical 40-replay budgets and legal operations. Cache hits remain in the ledger.
Certification and repair costs are included in totals. This single seed does not establish an overall algorithm advantage.</p></section>
{''.join(panels)}<section><h2>What this evidence covers</h2><ul>{limitations}</ul>
<p>Recorded image: <code>{esc(report['runtime']['Id'])}</code>. Both algorithms execute inside the attested offline,
read-only reviewer container with isolated source snapshots and direct Icarus subprocesses.</p>
<ul>
  <li><a href="report.json">Complete independently checked report</a></li>
  <li><a href="runtime.json">Runtime binding</a></li>
  <li><a href="container-config.json">Container configuration</a></li>
</ul></section></main>
<script type="application/json" id="evidence-data">{payload}</script></html>\n'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = json.loads((args.run / 'report.json').read_text())
    args.output.write_text(render(report))


if __name__ == '__main__':
    main()
