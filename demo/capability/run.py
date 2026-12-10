#!/usr/bin/env python3
"""Reproduce the fixed SPI firmware/capability demonstration on local CPUs."""
import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.spi_capability_gate import waveform


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def call(script, arguments, output, label, expect_success=True):
    command = [sys.executable, str(ROOT/script)] + [str(v) for v in arguments]
    started = time.monotonic()
    log = output/(label+'.log')
    proc = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = proc.communicate(timeout=1200)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = proc.communicate()
        log.write_text(stdout+stderr+'\nRunner interrupted or timed out; inconclusive.\n')
        raise
    log.write_text(stdout+stderr)
    print(stdout, end='', flush=True)
    if expect_success is not None and (proc.returncode == 0) != expect_success:
        raise RuntimeError(f'{label}: unexpected exit {proc.returncode}; see {log}')
    return dict(command=command, exit_code=proc.returncode,
                elapsed_seconds=time.monotonic()-started, log=log.name,
                log_sha256=sha(log))


def key(row):
    return row['image'], row['command'], row['phase'], row['offset']


def records(path):
    rows = {}
    for line in path.read_text().splitlines():
        row = json.loads(line)
        identity = key(row)
        if identity in rows:
            raise ValueError(f'duplicate observation: {identity}')
        rows[identity] = row
    return rows


def input_changes(events):
    # The undriven MISO input has a pull-up in both independent pad models.
    prior, changes = 10, []
    for event in events:
        tick, pins = event[:2]
        pins |= 2
        if pins != prior:
            changes.append([tick, pins])
            prior = pins
    return changes


def miso_changes(events):
    prior, changes = (1, 0), []
    for tick, pins, enables in events:
        value = (pins >> 1) & 1
        enabled = (enables >> 1) & 1
        current = value, enabled
        if current != prior:
            changes.append(dict(time_units=tick, value=value, enabled=enabled))
            prior = current
    return changes


def compare(model, rtl):
    if set(model) != set(rtl) or len(rtl) != 8192:
        raise ValueError('independent replay case identities or coverage differ')
    fields = ('response', 'rx', 'fault', 'paused', 'released', 'ownership',
              'setup', 'hold', 'sample', 'enabled', 'hold_lower_bound')
    for identity, row in rtl.items():
        expected = model[identity]['result']
        for field in fields:
            if row[field] != expected[field]:
                raise ValueError(f'model/RTL discrepancy {identity} {field}: '
                                 f'{expected[field]!r} != {row[field]!r}')
        if miso_changes(row['transitions']) != expected['transitions']:
            raise ValueError(f'MISO transitions differ: {identity}')
        events, _ = waveform(row['command'], 6, row['phase'], row['offset'])
        if input_changes(row['input_transitions']) != input_changes(events):
            raise ValueError(f'independently generated input waveform differs: {identity}')
        if not row['waveform_ok'] or row['error']:
            raise ValueError(f'invalid waveform or loader state: {identity}')
        if row['release_unit'] >= row['cs_rise_unit']:
            raise ValueError(f'output release is not strictly before CS rise: {identity}')
        if bool(row['violations']) != bool(model[identity]['failures']):
            raise ValueError(f'model/RTL whole-transaction verdict differs: {identity}')


def summarize(rows):
    groups = {}
    for row in rows.values():
        group = groups.setdefault(row['image'], dict(cases=0, passed=0,
                                 minimum_setup_units=10**9,
                                 minimum_hold_units=10**9, failures_by_requirement={}))
        group['cases'] += 1
        group['passed'] += not row['violations']
        group['minimum_setup_units'] = min(group['minimum_setup_units'], min(row['setup']))
        group['minimum_hold_units'] = min(group['minimum_hold_units'], min(row['hold']))
        for failure in row['violations']:
            group['failures_by_requirement'][failure] = group['failures_by_requirement'].get(failure, 0)+1
    return groups


def draw_waveform(early, repaired):
    last_rise = (early['offset']+180)*16+early['phase']
    left, right, scale = last_rise-16, last_rise+8*16, 5
    def x(tick):
        return 148+(tick-left)*scale
    parts = ['<svg viewBox="0 0 930 210" role="img" aria-label="Measured MISO transitions before the first response sample">',
             '<rect width="930" height="210" fill="#f7fafb" rx="12"/>']
    sample = early['sample'][0]
    parts.append(f'<rect x="{x(sample-16)}" y="30" width="80" height="130" fill="#d8eae6"/>')
    for row, name, y, color in ((early, 'Original firmware', 80, '#9b452c'),
                               (repaired, 'Supplied repair', 135, '#08756b')):
        transitions = miso_changes(row['transitions'])
        value = 1
        for tr in transitions:
            if tr['time_units'] <= left:
                value = tr['value']
        points = [(x(left), y-22*value)]
        for tr in transitions:
            tick = tr['time_units']
            if left < tick <= right:
                points += [(x(tick), y-22*value), (x(tick), y-22*tr['value'])]
                value = tr['value']
        points.append((x(right), y-22*value))
        points_text = ' '.join(f'{a},{b}' for a,b in points)
        parts.append(f'<text x="12" y="{y-8}" font-size="13">{name}</text><polyline points="{points_text}" fill="none" stroke="{color}" stroke-width="3"/>')
    parts.append(f'<line x1="{x(sample)}" y1="22" x2="{x(sample)}" y2="164" stroke="#243d69" stroke-width="2" stroke-dasharray="4 4"/>')
    parts.append(f'<text x="{x(sample-16)-80}" y="20" font-size="12">Required 50 ns setup</text>')
    for delta in (0, 2, 4, 6, 8):
        px = x(last_rise+delta*16)
        parts.append(f'<text x="{px}" y="181" text-anchor="middle" font-size="12">{delta*50} ns</text>')
    parts.append('<text x="530" y="203" text-anchor="middle" font-size="12">Time after the last command sample • A5 • half-cycle phase</text></svg>')
    return ''.join(parts)


def render(report, output):
    groups = report['groups']
    early, repair = report['example']['early'], report['example']['repair']
    ns = lambda units: f'{units*3.125:g}'
    table = ''.join('<tr><td>'+html.escape(name)+'</td><td>'+str(g['passed'])+' / '+str(g['cases'])+'</td><td>'+ns(g['minimum_setup_units'])+' ns</td></tr>'
                    for name,g in groups.items())
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Firmware fix or chip limit?</title><style>
*{box-sizing:border-box}body{margin:0;background:#f0f4f5;color:#182c3b;font:16px/1.55 system-ui,sans-serif}main{max-width:1080px;margin:auto;padding:42px 28px 60px}.eyebrow{font-size:12px;letter-spacing:.15em;text-transform:uppercase;color:#496778}h1{font-size:42px;line-height:1.12;margin:14px 0 16px;letter-spacing:-.03em}h2{font-size:23px;margin:0 0 12px}p{max-width:860px}.lead{font-size:19px;color:#456071}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:15px;margin:28px 0}.card,section{background:#fff;border:1px solid #d7e1e5;border-radius:16px;padding:22px}.card strong{display:block;font-size:30px;margin:8px 0}.card p{font-size:14px;margin:9px 0}.card a{font-size:14px}.status{font-size:12px;letter-spacing:.06em;text-transform:uppercase}.limit{border-top:4px solid #925139}.feasible{border-top:4px solid #008579}.unknown{border-top:4px solid #9a8145}section{margin:18px 0;padding:26px}a{color:#116d83}code{background:#edf2f5;padding:3px 6px;border-radius:4px;font-size:14px}table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;border-bottom:1px solid #e1e7eb;padding:10px 7px}small,.scope{color:#516b7a;font-size:13px}svg{width:100%;height:auto;margin:15px 0}summary{cursor:pointer;font-weight:600}pre{overflow:auto;background:#f0f4f6;padding:14px;font-size:13px}.footer{font-size:13px;color:#536c78}@media(max-width:720px){.cards{grid-template-columns:1fr}main{padding:24px 16px}h1{font-size:34px}section{padding:19px}}
</style><main><div class="eyebrow">Programmable protocol emulator, measured capability demonstration</div>
<h1>Firmware fix or chip limit?</h1><p class="lead">The same chip can reject a deadline, validate a firmware change, and say when the evidence is incomplete.</p>
<p>This demonstration uses a declared synthetic SPI task: receive a command, return <code>80</code> for <code>A5</code> and <code>00</code> otherwise, preserve command readback, and meet 50 ns setup and hold. The core runs at 20 MHz.</p>
<div class="cards"><div class="card limit"><span class="status">Impossible under the digital model</span><strong>150 ns</strong><p>No immutable program can satisfy the complete declared task at this response gap.</p><a href="#bound">Inspect the limiting dependency</a></div>
<div class="card feasible"><span class="status">Demonstrated feasible in the test matrix</span><strong>300 ns</strong><p>A supplied one-instruction repair passes all 2,048 independent pin-level cases.</p><a href="#repair">Inspect the measured repair</a></div>
<div class="card unknown"><span class="status">Not analyzed</span><strong>200 / 250 ns</strong><p>These gaps remain unknown. No minimum feasible gap or globally optimal program is claimed.</p><a href="#scope">Inspect the scope</a></div></div>
<section id="repair"><h2>One instruction changes the result</h2><p>The original program waits for the final clock rise before sampling the last command bit. The supplied repair uses a counted delay to sample earlier, exploiting this peer's specified prefix timing.</p>
<p>Word 12: <code>8006. WAIT SCLK high</code> → <code>2009. WAIT 9</code>. The hardware and all other program words stay unchanged. The repair was supplied by manual analysis; this tool did not synthesize it.</p>'''
    page += draw_waveform(early, repair)
    page += f'<p>In the example above, both return the correct byte. Original first-bit setup: <strong>{ns(early["setup"][0])} ns</strong>; repair: <strong>{ns(repair["setup"][0])} ns</strong>; required: <strong>50 ns</strong>.</p>'
    page += '<table><thead><tr><th>Program</th><th>Passing transactions</th><th>Smallest measured setup</th></tr></thead><tbody>'+table+'</tbody></table><p class="scope">256 commands × four phases × two start offsets per image. The changed-write negative control must fail. These are whole-transaction verdicts, including readback, ownership, hold and completion.</p></section>'
    page += '''<section id="bound"><h2>Why 150 ns is excluded</h2><p>Commands <code>A4</code> and <code>A5</code> are identical until their final bit is disclosed, yet require opposite first response bits. At a permitted half-cycle phase, the input synchronizer and instruction execution cannot produce different driven outputs by the required setup deadline.</p><table><tr><th>Relative to the last command sample</th><th>Event</th></tr><tr><td>−50 ns</td><td>The final MOSI bit is disclosed.</td></tr><tr><td>−25 / +25 ns</td><td>First and second synchronizer captures.</td></tr><tr><td>+75 ns</td><td>An instruction can first use the distinguishing input.</td></tr><tr><td>+100 ns</td><td>The response must already be stable for 50 ns setup.</td></tr><tr><td>+125 ns</td><td>Earliest possible distinguishing driven output.</td></tr></table><p>The formal check couples two copies of the actual RTL with the same arbitrary 1,024-bit instruction image and 147-bit initial state. It excludes opposite driven answers through the relevant deadline. A later satisfiable control checks that the exclusion is not vacuous; that control is not itself a reachable full SPI program.</p></section>
<section id="scope"><h2>What this establishes</h2><p>The 300 ns answer is a complete witness on the declared 2,048-case matrix. The 150 ns answer follows from the two-history bound and its explicit embedding into this SPI contract. The unknown cases have not been searched.</p><p>This is ideal digital RTL and solver evidence. Four phases do not prove continuous phase coverage. No analog pad delay, SDF, jitter, variable synchronizer latency or silicon measurement is included. Solver logs are reproducible evidence, not separately checked proof certificates.</p><p>Program synthesis and no-program reasoning have established predecessors. This demonstration supports an engineering-integration contribution; it does not establish first invention or competition selection.</p><details><summary>Reproduce and inspect the evidence</summary><pre>.venv/bin/python demo/capability/run.py --output build/capability-new</pre><ul>
  <li><a href="report.json">Source-bound JSON report</a></li>
  <li><a href="programs.json">Exact program words</a></li>
  <li><a href="rtl/report.json">Independent RTL report</a></li>
  <li><a href="proof/report.json">Formal report</a></li>
  <li><a href="model/report.json">Separate model report</a></li>
</ul><p>The runner requires the installed local simulator and formal tools. It refuses an existing output directory. Source and old results are preserved.</p></details></section>'''
    page += '<p class="footer">Generated from a fresh completed run. Source identity, tool reports, raw observations and negative controls are retained beside this page.</p></main></html>'
    (output/'index.html').write_text(page)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT):
        raise ValueError('output must be inside this checkout')
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT/'experiments/spi_g6_programs.json'
    (output/'programs.json').write_bytes(source.read_bytes())
    images = json.loads(source.read_text())
    (output/'control-program.json').write_text(json.dumps({'early_compare': images['early_compare']})+'\n')
    report = dict(schema=1, status='running', parent_python=sys.version,
                  platform=platform.platform(), scope='Fixed ideal-digital SPI task; no silicon or originality certification.',
                  commands={})
    started = time.monotonic()
    files = [Path(__file__), source, ROOT/'experiments/spi_g6_probe.py',
             ROOT/'experiments/spi_g6_validate.py', ROOT/'experiments/rtl/spi_g6_tb.v',
             ROOT/'experiments/spi_capability_proof.py', ROOT/'src/project.v',
             ROOT/'src/programmable_output.v', ROOT/'docs/spi-g6-capability-plan.md',
             ROOT/'docs/spi-capability-review.md',
             ROOT/'experiments/spi_capability_gate.py', ROOT/'experiments/firmware_capability_gate.py',
             ROOT/'tools/program_timing.py', ROOT/'tools/spi_timing_contract.py']
    try:
        report['source_hashes'] = {str(p.relative_to(ROOT)):sha(p) for p in files}
        report['commands']['model'] = call('experiments/spi_g6_probe.py', ['--output',output/'model'], output, 'model')
        report['commands']['rtl'] = call('experiments/spi_g6_validate.py', ['--programs',output/'programs.json','--output',output/'rtl'], output, 'rtl')
        modeled = records(output/'model/observations.jsonl')
        observed = records(output/'rtl/observations.jsonl')
        compare(modeled, observed)
        report['groups'] = summarize(observed)
        if report['groups']['wait9_repair']['passed'] != 2048:
            raise ValueError('supplied firmware repair does not meet the fixed matrix')
        if report['groups']['mutated_write']['passed'] == 2048:
            raise ValueError('changed-write control was not detected')
        report['commands']['positive'] = call('experiments/spi_g6_validate.py', ['--programs',output/'control-program.json','--output',output/'positive','--gap','7'], output, 'positive')
        positive = records(output/'positive/observations.jsonl')
        expected_positive = {('early_compare',c,p,o) for c in range(256) for p in (0,1,8,15) for o in (32,47)}
        if set(positive) != expected_positive or any(r['violations'] for r in positive.values()):
            raise ValueError('G7 positive control did not pass')
        report['commands']['shifted'] = call('experiments/spi_g6_validate.py', ['--programs',output/'control-program.json','--output',output/'shifted','--shift-first-reply','--command','165'], output, 'shifted', False)
        shifted_report = json.loads((output/'shifted/report.json').read_text())
        shifted = records(output/'shifted/observations.jsonl')
        expected_shifted = {('early_compare',165,p,o) for p in (0,1,8,15) for o in (32,47)}
        if (shifted_report['status'] != 'waveform_error' or set(shifted) != expected_shifted
                or any(r['waveform_ok'] or 'waveform' not in r['violations'] for r in shifted.values())):
            raise ValueError('shift control lacks eight identified waveform-audit rejections')
        report['answers'] = [dict(gap_ns=150, verdict='unknown', scope='Formal result pending.'),
                             dict(gap_ns=300, verdict='demonstrated_feasible', scope='2,048-case independent RTL matrix; supplied WAIT9 image.'),
                             dict(gap_ns=200, verdict='unknown', scope='Not analyzed.'),
                             dict(gap_ns=250, verdict='unknown', scope='Not analyzed.')]
        report['example'] = {'early':observed[('early_compare',165,8,32)],
                             'repair':observed[('wait9_repair',165,8,32)]}
        report['agreement'] = dict(cases=8192, all_model_observations=True,
                                   all_whole_transaction_verdicts=True,
                                   independently_generated_input_waveforms=True,
                                   strict_release_before_cs=True,
                                   positive_control_cases=2048,
                                   altered_write_rejected=True, altered_input_rejected=True,
                                   altered_input_control_cases=8)
        report['commands']['proof'] = call('experiments/spi_capability_proof.py', ['--output',output/'proof'], output, 'proof', None)
        proof = json.loads((output/'proof/report.json').read_text())
        if any(sha(ROOT/path) != expected for path, expected in report['source_hashes'].items()):
            raise ValueError('A source input changed during the demonstration')
        if proof.get('status') == 'unknown':
            report['status'] = 'inconclusive'
            report['answers'][0]['scope'] = 'Formal check returned unknown; inspect proof/report.json.'
            print('Inconclusive formal check; completed RTL evidence retained:', output/'report.json')
            return 2
        if not (report['commands']['proof']['exit_code'] == 0 and proof.get('status') == 'verified'
                and proof.get('bound_verified') and proof.get('control_verified')):
            raise ValueError('formal bound and nonvacuity control are not verified')
        report['answers'][0] = dict(gap_ns=150, verdict='proven_impossible', scope='Declared digital model and complete command-dependent task; conditional two-history embedding.')
        report['status'] = 'complete'
        render(report, output)
    except Exception as error:
        report['status'] = 'error'
        report['error'] = str(error)
        raise
    finally:
        report['elapsed_seconds'] = time.monotonic()-started
        report['source_hashes_after_run'] = {str(p.relative_to(ROOT)):sha(p) for p in files if p.exists()}
        report['artifacts'] = {str(p.relative_to(output)):sha(p) for p in sorted(output.rglob('*'))
                               if p.is_file() and p.name != 'report.json'}
        report['child_reports'] = {str(p.relative_to(output)):sha(p) for p in sorted(output.rglob('report.json'))
                                  if p != output/'report.json'}
        (output/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print('Complete:', output/'index.html')


if __name__ == '__main__':
    sys.exit(main())
