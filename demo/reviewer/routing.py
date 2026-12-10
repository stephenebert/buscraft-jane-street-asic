#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fresh configurable-routing reviewer; fixed-bank flex-v2 stays in flex.py."""
import html
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from demo.reviewer.run import snapshot, container_audit, sha, require, git
from demo.reviewer.flex import save

CHAPTERS = ('routing-public', 'routing-host', 'routing-controls', 'host', 'isa', 'timing',
            'recipe-engine0', 'recipe-engine1')
RECIPE_ROUTES = {0: [6, 1, 4, 3], 1: [2, 5, 0, 7]}


def commands(output):
    result = {}
    for name, script, extra in (
        ('routing-public', 'experiments/pin_routing/run.py', ['--rtl-dir', str(ROOT / 'src')]),
        ('routing-host', 'experiments/pin_routing/host_check.py', []),
        ('routing-controls', 'experiments/pin_routing/check.py', []),
        ('host', 'experiments/flexibility/check_host.py', ['--hardware-profile', 'flex-v3']),
        ('isa', 'experiments/flexibility/check_isa.py', ['--hardware-profile', 'flex-v3']),
        ('timing', 'tools/check_flex_timing_migration.py', ['--hardware-profile', 'flex-v3']),
        ('recipe-engine0', 'experiments/recipe_preflight/reviewer.py', []),
        ('recipe-engine1', 'experiments/recipe_preflight/reviewer.py', []),
    ):
        command = [sys.executable, '-B', str(ROOT / script),
                   '--output-dir' if name == 'timing' else '--output', str(output / name)] + extra
        if name.startswith('recipe'):
            engine = int(name[-1])
            command += ['--hardware-profile', 'flex-v3', '--engine', str(engine),
                        '--pin-mapping', ','.join(map(str, RECIPE_ROUTES[engine])), '--writable-mask', '4']
        elif name != 'timing':
            command += ['--iverilog', '/opt/oss-cad-suite/bin/iverilog', '--vvp', '/opt/oss-cad-suite/bin/vvp']
        result[name] = command
    return result


def validate_chapter(name, directory):
    child = json.loads((directory / 'report.json').read_text())
    require(child['status'] in ('pass', 'passed'), 'Incomplete routing chapter: ' + name)
    if name == 'routing-public':
        from experiments.pin_routing.run import audit
        observed = audit(directory, (directory / 'simulation.log').read_text())
        require(observed['directed_cases'] == 151 and all(child[k] == v for k, v in observed.items()),
                'Routing public-port observations differ')
    elif name == 'routing-host':
        observed = json.loads((directory / 'public-pins/result.json').read_text())
        require(observed['status'] == 'pass' and observed['cases'] == child['cases'] and len(child['cases']) == 7,
                'Routing host observations differ')
    elif name == 'routing-controls':
        require(child['compatibility']['status'] == 'pass' and child['compatibility']['directed_cases'] == 32,
                'Default-route architecture compatibility incomplete')
        require({r['name'] for r in child['controls']} == {'ownership_validation_disabled', 'ownership_mask_disabled'}
                and all(r['rejected'] is True for r in child['controls']), 'Routing controls incomplete')
    elif name in ('host', 'isa', 'timing'):
        require(child['hardware_profile'] == 'flex-v3', 'Wrong chapter circuit: ' + name)
    else:
        from experiments.recipe_preflight.reviewer_audit import audit_release
        require(audit_release(directory) == child, 'Recipe raw re-audit differs')
        engine = int(name[-1])
        require(child['hardware_profile'] == 'flex-v3' and child['engine'] == engine and
                child['pin_mapping'] == RECIPE_ROUTES[engine] and child['writable_mask'] == 4,
                'Wrong recipe circuit/physical routing')
    return child


def render(output, report):
    descriptions = {
        'routing-public': '151 public-port cases: all 64 input and 64 output mappings, ownership, shared-wire UART and peer isolation.',
        'routing-host': 'Seven host API scenarios: route readback, atomic conflicts, input-only permissions and live peer isolation.',
        'routing-controls': 'The earlier 32-case architecture matrix on default routes, plus two deliberately broken ownership implementations.',
        'host': 'Shared transport, paused register writes, timeout behavior and two deliberately broken host adapters on the routing circuit.',
        'isa': 'Extended addresses through word 127, preserving the lost-address-bit control on the routing circuit.',
        'timing': 'SPI, UART and extended-address predictions checked against physical pins on both engines using nondefault maps.',
        'recipe-engine0': 'Eight candidates × 120 histories. SDA/SCL/event/IRQ use UIO 6/1/4/3; only event P2 may drive.',
        'recipe-engine1': 'The same recipe matrix using UIO 2/5/0/7, including the short-read and stale-register failures.',
    }
    cards = ''.join('<article><h2><a href="' + name + ('/index.html' if name.startswith('recipe') else '/report.json') + '">' + html.escape(name) + '</a></h2><p>' + descriptions[name] + '</p></article>' for name in CHAPTERS)
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Two engines, configurable protocol pins</title><style>
body{margin:0;background:#f4f3ee;color:#202b32;font:17px/1.6 system-ui,sans-serif}main{max-width:1050px;margin:auto;padding:40px 24px}h1{font-size:clamp(32px,5vw,54px);line-height:1.08;max-width:850px}h2{font-size:21px}a{color:#00685d}.tag{font:13px ui-monospace,monospace;color:#4b635e}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:18px}article{border-top:2px solid #8daba5;padding:12px 5px}code{overflow-wrap:anywhere}section{margin-top:32px}table{border-collapse:collapse;width:100%}td,th{padding:8px;text-align:left;border-bottom:1px solid #ccd2cd}svg{width:100%;height:auto}</style>
<main><p class="tag">BUSCRAFT, FRESH DIGITAL EXECUTION, CONFIGURABLE PHYSICAL PINS</p>
<h1>Put either protocol engine on the wire you need.</h1>
<p>Each independent engine has 128 instruction words and four logical pins. Map those logical pins to any of eight UIO pins; both engines can observe one wire, while explicit permissions reserve each output for one owner.</p>
<svg viewBox="0 0 960 190" role="img" aria-label="Engine 0 recipe logical pins map to UIO6,1,4,3; engine 1 recipe pins map to UIO2,5,0,7. Each chapter runs independently."><g fill="none" stroke="#557a70" stroke-width="2"><rect x="5" y="20" width="300" height="65" rx="4"/><rect x="5" y="110" width="300" height="65" rx="4"/><path d="M305 52H410L530 120H650M305 142H410L530 52H650"/><rect x="650" y="20" width="300" height="65" rx="4"/><rect x="650" y="110" width="300" height="65" rx="4"/></g><g font-family="system-ui,sans-serif" font-size="19" fill="#202b32"><text x="20" y="47">Engine 0, P0 P1 P2 P3</text><text x="20" y="71" font-size="14">Recipe chapter 0, event on P2</text><text x="20" y="137">Engine 1. P0 P1 P2 P3</text><text x="20" y="161" font-size="14">Recipe chapter 1, event on P2</text><text x="666" y="59">UIO 2 / 5 / 0 / 7</text><text x="666" y="149">UIO 6 / 1 / 4 / 3</text></g></svg>
<p>The two recipe chapters run separately. Routing is configured while stopped and read back before arming. Only logical event P2 is writable in these examples. The host link is shared and serialized; configuration does not reset a running peer.</p>
<section><h2>Configure, execute, inspect the pins</h2><p>These eight fresh chapters execute the qualified routing RTL. The controls preserve actual failures. Select either recipe chapter to compare short-read traces and inspect all 960 histories for that engine.</p><div class="grid">''' + cards + '''</div></section>
<section><h2>Choose the physical interface explicitly</h2><table><tr><th>Profile</th><th>Protocol wiring</th><th>Capacity</th></tr><tr><td>legacy-v1</td><td>UIO 4–7; legacy host control on UIO 0–2</td><td>64 words</td></tr><tr><td>flex-v2</td><td>Fixed UIO banks 0–3 and 4–7</td><td>128 words per engine</td></tr><tr><td>flex-v3</td><td>Each logical pin selects UIO 0–7; exclusive output reservations</td><td>128 words per engine</td></tr></table><p>Release every host UIO output for flex-v2 and flex-v3. Profile selection is an operator assertion; the host cannot discover silicon identity. Reset restores default routes and invalidates loaded programs and the transport object. Reload the complete configuration after reset or power loss.</p></section>
<section><h2>Evidence and limits</h2><p><a href="submission-binding.json">Submission binding</a> checks promoted source and metadata. <a href="physical-binding.json">Physical binding</a> verifies retained raw timing reports and official prechecks for this exact routing candidate. The historical qualification identifies its routed functional replay; the release checks run fresh RTL and gate tests separately. This reviewer reruns digital demonstrations, not the physical flow.</p><p>There is no assembled-board or manufactured-silicon measurement. Routed replay has no SDF annotation. Routing adds neither physical pins, FIFOs, DMA nor an inter-engine event channel. The fixed-bank flex-v2 page and historical receipts remain separate; their physical and latency results are not relabeled as Buscraft evidence.</p><ul>
  <li><a href="report.json">Run report</a></li>
  <li><a href="source-manifest.json">Exact source hashes</a></li>
  <li><a href="container-config.json">Execution environment</a></li>
</ul></section></main></html>'''
    (output / 'index.html').write_text(page)


def run(output):
    output = Path(output).resolve()
    require(output.is_relative_to(ROOT / 'build'), 'Output must be within the isolated build mount')
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema='routing-reviewer-v1', hardware_profile='flex-v3', status='running', commands={}, chapters={})
    try:
        sources = snapshot()
        save(output / 'source-manifest.json', sources)
        report['revision'] = git('rev-parse', 'HEAD').decode().strip()
        report['environment'] = container_audit(output)
        from tools.check_routing_submission import verify as verify_submission
        from tools.check_routing_evidence import verify as verify_physical
        report['submission_binding'] = verify_submission(ROOT)
        report['physical_binding'] = verify_physical(ROOT)
        save(output / 'submission-binding.json', report['submission_binding'])
        save(output / 'physical-binding.json', report['physical_binding'])
        for name, command in commands(output).items():
            report['commands'][name] = command
            with (output / (name + '.log')).open('w') as log:
                env = dict(os.environ, OSS_CAD_SUITE='/opt/oss-cad-suite', ICARUS_BIN_DIR='/opt/reviewer/icarus-bin')
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1200, env=env)
            require(result.returncode == 0, 'Routing chapter failed: ' + name)
            child = validate_chapter(name, output / name)
            report['chapters'][name] = dict(report_sha256=sha(output / name / 'report.json'), status=child['status'])
        require(snapshot() == sources, 'Source changed during routing reviewer run')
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
