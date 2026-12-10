#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fresh two-engine reviewer chapters; historical single-engine results stay separate."""
import hashlib
import html
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from demo.reviewer.run import snapshot, container_audit, sha, require, git


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def physical_binding(output, sources):
    path = ROOT / 'results/flexibility_prototype.json'
    manifest_path = ROOT / 'results/flexibility_evidence/manifest.json'
    require(sha(manifest_path) == 'd51507f26c15390210ec30518bf549d382f92f80fbb566eed292e0710de7aee7',
            'Retained physical inventory differs from qualified package')
    require(sha(path) == 'db5def93da07c81ffc4acb5afb8d17ec801bbb4e3597604e97a4f2ad8c896123',
            'Retained physical summary differs from qualified package')
    manifest = json.loads(manifest_path.read_text())
    qualification = json.loads(path.read_text())
    require(len(manifest['files']) == 59 and
            qualification['physical']['status'] == 'passed_local_pinned_flow_and_official_precheck' and
            qualification['physical']['full_flow_complete'] is True and
            qualification['physical']['official_precheck_complete'] is True,
            'Incomplete retained physical qualification')
    for record in manifest['files']:
        target = ROOT / record['copy']
        require(sha(target) == record['sha256'], 'Changed archived physical evidence: ' + str(target))
    pins = {
        'experiments/flexibility/rtl/flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
        'experiments/flexibility/rtl/flex_loader.v': '4556dc4d8e4946fca0c967f9bc4947cf2b5b91e08541cda28c7eb6ae585b659c',
        'experiments/flexibility/rtl/flex_top.v': '790f28557f54be22a43e61c9b57b1cc773017ed632da00a90fe52e995a6b9495',
    }
    require(qualification['rtl_sha256'] == pins, 'Qualified summary binds different RTL')
    require(all(sources.get(n) == digest for n, digest in pins.items()), 'RTL differs from physically qualified candidate')
    result = dict(hardware_profile='flex-v2', rtl_sha256=pins, rerun=False,
                  summary_sha256=sha(path), manifest_sha256=sha(manifest_path), retained_artifacts_verified=len(manifest['files']),
                  scope='Binds unchanged RTL to retained extracted timing and official precheck. No new layout, SDF or silicon test.')
    save(output / 'physical-binding.json', result)
    return result


def render(output, report):
    cards = []
    for name, detail in (
        ('recipe-engine0', 'Eight candidates, 120 histories each; repaired firmware and two flawed controls.'),
        ('recipe-engine1', 'The same recipe matrix on the other physical pin bank.'),
        ('architecture', 'Independent trigger and 101-word diagnostic UART, extended capacity and peer isolation.'),
        ('host', 'Shared host transport, paused register writes, timeout handling and deliberately broken adapters.'),
        ('timing', 'Model predictions checked against pins for SPI, UART and extended-address programs on both engines.'),
        ('isa', 'Extended branches and word 127, with a lost-address-bit control.'),
    ):
        page = name + ('/index.html' if name.startswith('recipe') else '/report.json')
        cards.append('<article><h2><a href="'+page+'">'+html.escape(name)+'</a></h2><p>'+detail+'</p></article>')
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Two independent protocol engines</title><style>
body{margin:0;background:#f4f3ee;color:#202b32;font:17px/1.6 system-ui,sans-serif}main{max-width:1050px;margin:auto;padding:40px 24px}h1{font-size:clamp(32px,5vw,54px);line-height:1.08;max-width:850px}h2{font-size:20px}a{color:#00685d}.tag{font:13px ui-monospace,monospace;color:#4b635e}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:18px}article{border-top:2px solid #8daba5;padding:12px 5px}svg{width:100%;height:auto}code{overflow-wrap:anywhere}section{margin-top:32px}table{border-collapse:collapse;width:100%}td,th{padding:8px;text-align:left;border-bottom:1px solid #ccd2cd}</style>
<main><p class="tag">FLEX-V2. FRESH DIGITAL EXECUTION, TWO PIN BANKS</p><h1>Keep the serial link running while you debug a transaction.</h1>
<p>Two independent engines each have 128 writable instructions and four pins. The 64-word interrupt trigger now has room to grow; the other engine can run a separate protocol without sharing its program counter.</p>
<svg viewBox="0 0 960 190" role="img" aria-label="Host shares one loader link; engine 0 and engine 1 each own 128 instructions and four separate pins"><g fill="none" stroke="#557a70" stroke-width="2"><rect x="5" y="58" width="190" height="70" rx="4"/><path d="M195 93H270V43H350M270 93V143H350"/><rect x="350" y="8" width="330" height="70" rx="4"/><rect x="350" y="108" width="330" height="70" rx="4"/><path d="M680 43H750M680 143H750"/></g><g font-family="system-ui,sans-serif" font-size="20" fill="#202b32"><text x="24" y="88">Shared host link</text><text x="24" y="113" font-size="14">UI input / UO reply</text><text x="370" y="38">Engine 0, 128 words</text><text x="370" y="63" font-size="15">Trigger: 64 used, 64 free</text><text x="370" y="138">Engine 1, 128 words</text><text x="370" y="163" font-size="15">Diagnostic UART: 101 used, 27 free</text><text x="765" y="50">UIO 0–3</text><text x="765" y="150">UIO 4–7</text></g></svg>
<p>The host link is serialized. The engines execute independently on every clock. Pin ownership is fixed; there is no crossbar, FIFO or DMA.</p>
<section><h2>Configure, check, inspect</h2><p>The recipe chapters reconstruct actual public-pin traffic and compare it with the requested event. A stale register or the preserved short-read defect must be rejected. Select a chapter to inspect the recorded waveform and full evidence.</p><div class="grid">''' + ''.join(cards) + '''</div></section>
<section><h2>What changed at the connector</h2><table><tr><th>Profile</th><th>Protocol pins</th><th>Pico drives UIO</th><th>Capacity</th></tr><tr><td>legacy-v1</td><td>UIO 4–7</td><td>UIO 0–2</td><td>64 words</td></tr><tr><td>flex-v2</td><td>UIO 0–3 and 4–7</td><td>None</td><td>128 per engine</td></tr></table><p>Select the profile before connecting. The host cannot discover the silicon identity from this interface. Release every Pico UIO output for flex-v2. Reset invalidates both loaded programs and the shared transport object.</p></section>
<section><h2>Evidence and limits</h2><p>This page is generated from fresh two-engine executions. The <a href="submission-binding.json">submission binding</a> checks that the promoted source and metadata select the qualified circuit. The <a href="physical-binding.json">physical binding</a> verifies unchanged RTL against the retained routed-circuit, timing and official precheck evidence; those physical checks are not rerun here. Board and complete Linux migration results have separate source-bound commands and receipts in <code>docs/flex-migration.md</code>.</p><p>No assembled board or manufactured silicon has been measured. Host-assisted deadlines require new measurements for the three-exchange loader. Historical single-engine comparisons do not establish the candidate's latency or superiority.</p><ul>
  <li><a href="report.json">Run report</a></li>
  <li><a href="source-manifest.json">Exact source hashes</a></li>
  <li><a href="container-config.json">Execution environment</a></li>
</ul></section></main></html>'''
    (output / 'index.html').write_text(page)


def run(output):
    output = Path(output).resolve()
    require(output.is_relative_to(ROOT / 'build'), 'Output must be within the isolated build mount')
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema='flex-reviewer-v1', hardware_profile='flex-v2', status='running', commands={}, chapters={})
    try:
        sources = snapshot()
        save(output / 'source-manifest.json', sources)
        report['revision'] = git('rev-parse', 'HEAD').decode().strip()
        report['environment'] = container_audit(output)
        report['physical_binding'] = physical_binding(output, sources)
        from tools.check_flex_submission import verify as verify_submission
        report['submission_binding'] = verify_submission(ROOT)
        save(output / 'submission-binding.json', report['submission_binding'])
        for name, script, extra in (
            ('architecture', 'experiments/flexibility/run.py', []),
            ('host', 'experiments/flexibility/check_host.py', []),
            ('isa', 'experiments/flexibility/check_isa.py', []),
            ('timing', 'tools/check_flex_timing_migration.py', []),
            ('recipe-engine0', 'experiments/recipe_preflight/reviewer.py', ['--hardware-profile', 'flex-v2', '--engine', '0']),
            ('recipe-engine1', 'experiments/recipe_preflight/reviewer.py', ['--hardware-profile', 'flex-v2', '--engine', '1']),
        ):
            command = [sys.executable, '-B', str(ROOT / script), '--output-dir' if name == 'timing' else '--output', str(output / name)] + extra
            if name in ('architecture', 'host', 'isa'):
                command += ['--iverilog', '/opt/oss-cad-suite/bin/iverilog', '--vvp', '/opt/oss-cad-suite/bin/vvp']
            report['commands'][name] = command
            with (output / (name + '.log')).open('w') as log:
                import os
                env = dict(os.environ, OSS_CAD_SUITE='/opt/oss-cad-suite', ICARUS_BIN_DIR='/opt/reviewer/icarus-bin')
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1200, env=env)
            require(result.returncode == 0, 'Candidate chapter failed: ' + name)
            path = output / name / 'report.json'
            child = json.loads(path.read_text())
            require(child['status'] in ('pass', 'passed'), 'Incomplete candidate chapter: ' + name)
            if name.startswith('recipe'):
                from experiments.recipe_preflight.reviewer_audit import audit_release
                require(audit_release(output / name) == child, 'Recipe raw re-audit differs')
                require(child['hardware_profile'] == 'flex-v2' and child['engine'] == int(name[-1]), 'Wrong recipe circuit/bank')
            report['chapters'][name] = dict(report_sha256=sha(path), status=child['status'])
        require(snapshot() == sources, 'Source changed during candidate run')
        report['sources_unchanged'] = True
        render(output, report)
        report['status'] = 'complete'
    except Exception as error:
        report.update(status='failed', reason=str(error))
        raise
    finally:
        report['artifacts'] = {p.name: sha(p) for p in output.iterdir() if p.is_file() and p.name != 'report.json'}
        save(output / 'report.json', report)
    print('Complete: ' + str(output / 'index.html'), flush=True)
    return 0
