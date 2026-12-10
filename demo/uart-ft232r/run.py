#!/usr/bin/env python3
"""Reproduce the source-grounded FT232R UART firmware experiment locally."""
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
DECLARATION = 'c8b3645'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(script, output, label, arguments=(), allowed=(0,)):
    command = [sys.executable, str(ROOT/script), '--output', str(output/label), *arguments]
    log = output/(label+'.log')
    start = time.monotonic()
    proc = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        text, _ = proc.communicate(timeout=1800)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        # The validator owns a separate simulator process group. Let its
        # KeyboardInterrupt handler reap that group before forcing shutdown.
        try:
            os.killpg(proc.pid, signal.SIGINT)
        except ProcessLookupError:
            pass
        try:
            text, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            text, _ = proc.communicate()
        log.write_text(text+'\nAggregate interrupted or timed out; inconclusive.\n')
        raise
    log.write_text(text)
    print(text, end='', flush=True)
    if proc.returncode not in allowed:
        raise RuntimeError(f'{label} exited {proc.returncode}; inspect {log}')
    return dict(command=command, exit_code=proc.returncode,
                elapsed_seconds=time.monotonic()-start, log=log.name, log_sha256=sha(log))


def key(row):
    return tuple(row[k] for k in ('image','kind','command','rate','phase','offset'))


def read_rows(path):
    rows = {}
    keep = {'image','kind','command','rate','phase','offset','result',
            'events','transitions','violations','waveform_ok','error'}
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            if key(row) in rows:
                raise ValueError('Duplicate observation '+repr(key(row)))
            # Detailed rational audits remain in the raw file; comparison
            # needs only public measurements and input traces in memory.
            rows[key(row)] = {k:v for k,v in row.items() if k in keep}
    return rows


def identities(contract):
    phases, offsets = contract['phase_sixteenths'], contract['launch_offsets_clocks']
    rates = contract['rates']
    result = set()
    for kind, images, commands in (
            ('valid', contract['primary_images'], contract['valid_bytes']),
            ('bad_stop', contract['bad_stop_images'], contract['control_bytes'])):
        result.update((image,kind,byte,rate,phase,offset)
                      for image in images for byte in commands for rate in rates
                      for phase in phases for offset in offsets)
    result.update((image,'short_start',0,'nominal',phase,offset)
                  for image in contract['short_start_images'] for phase in phases for offset in offsets)
    control = contract['mutation_positive']
    result.update((control['image'],'valid',byte,control['rate'],control['phase_sixteenths'],offset)
                  for byte in contract['control_bytes'] for offset in offsets)
    return result


def changes(events):
    prior, result = 15, []
    for tick, value in events:
        if value != prior:
            result.append([tick,value])
            prior = value
    return result


def compare(model, rtl, expected):
    if set(model) != expected or set(rtl) != expected:
        raise ValueError('Incomplete or misidentified observation matrix')
    for identity in expected:
        a,b = model[identity],rtl[identity]
        if a['result'] != b['result']:
            raise ValueError(f'Public-observation disagreement {identity}: {a["result"]} / {b["result"]}')
        if a['events'] != b['events'] or changes(a['transitions']) != changes(b['transitions']):
            raise ValueError('Independent waveform disagreement '+repr(identity))
        if sorted(a['violations']) != sorted(b['violations']):
            raise ValueError('Requirement-verdict disagreement '+repr(identity))
        if not b['waveform_ok'] or b['error']:
            raise ValueError('Invalid stimulus or host interaction '+repr(identity))


def groups(rows):
    result = {}
    for row in rows.values():
        group = result.setdefault(row['image'], {}).setdefault(row['kind'],
                dict(cases=0, passed=0, failures_by_requirement={}))
        group['cases'] += 1
        group['passed'] += not row['violations']
        for violation in row['violations']:
            group['failures_by_requirement'][violation] = group['failures_by_requirement'].get(violation,0)+1
    return result


def render(report, output):
    labels = {'integer7':'Rounded timing: 7 clocks', 'aligned7_repair':'One-word alignment repair',
              'mutated_stop_check':'Stop-check mutation'}
    table = ''
    for image, kinds in report['groups'].items():
        cells = []
        for kind in ('valid','bad_stop','short_start'):
            group = kinds.get(kind)
            cells.append(f'{group["passed"]:,} / {group["cases"]:,}' if group else 'n/a')
        table += '<tr><td>'+labels[image]+'</td>'+''.join('<td>'+s+'</td>' for s in cells)+'</tr>'
    example = report.get('example')
    detail = ''
    if example:
        original, repaired = example['original'], example['repair']
        detail = (f'<p>One observed valid-frame failure: transmit <code>0x{original["command"]:02X}</code> at '
                  f'{html.escape(original["rate"])} rate and phase {original["phase"]}/16. '
                  f'The original reports <code>0x{original["result"]["readback"]:02X}</code>; '
                  f'the repair reports <code>0x{repaired["result"]["readback"]:02X}</code>.</p>')
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>A published UART mode, repaired in firmware</title><style>
*{box-sizing:border-box}body{margin:0;background:#eff4f5;color:#192f3c;font:16px/1.55 system-ui,sans-serif}main{max-width:1080px;margin:auto;padding:42px 28px 65px}.eyebrow{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:#526e7b}h1{font-size:40px;line-height:1.13;letter-spacing:-.03em;margin:14px 0 18px}.lead{font-size:20px;color:#415f70}h2{font-size:24px;margin:0 0 12px}section,.card{background:white;border:1px solid #d7e2e6;border-radius:15px;padding:25px;margin:18px 0}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}.card{border-top:4px solid #078575}.card strong{font-size:30px;display:block}.card p{font-size:14px}a{color:#126d82}code{background:#eef3f5;padding:3px 6px;border-radius:4px}th,td{text-align:left;border-bottom:1px solid #dce5e9;padding:12px 8px}table{border-collapse:collapse;width:100%;font-size:14px}.table{overflow:auto}.scope,footer{font-size:13px;color:#506b79}pre{background:#eef3f5;padding:14px;overflow:auto}summary{cursor:pointer;font-weight:600}@media(max-width:730px){.cards{grid-template-columns:1fr}.card{margin:0}main{padding:26px 16px}h1{font-size:33px}section{padding:20px}}
</style><main><div class="eyebrow">Second practical case, unchanged programmable core</div>
<h1>A published UART mode,<br>repaired in firmware</h1>
<p class="lead">Can the existing chip capture a command from an FT232R USB-to-serial adapter at its documented 3-megabaud setting?</p>
<div class="cards"><div class="card"><strong>3 Mbaud</strong><p>8 data bits, no parity, one stop bit. Requirements come from a named manufacturer datasheet.</p></div>
<div class="card"><strong>1 word</strong><p>A manually supplied alignment change. The 20 MHz core and the 16-word program size stay unchanged.</p></div>
<div class="card"><strong>24,576</strong><p>Valid-frame RTL cases for the repair, plus malformed-frame and stimulus-audit controls.</p></div></div>
<section><h2>What failed, and what changed</h2><p>Rounding the bit period to seven core clocks can put the last data sample and stop check too late. The repair advances the first data sample by one clock while retaining the same seven-clock spacing.</p>
<p>Word 8: <code>0x2004. WAIT 4</code> → <code>0x2003. WAIT 3</code>. Start validation is unchanged. This is an ordinary manual timing repair; no automatic synthesis is claimed.</p>'''+detail+'''
<div class="table"><table><thead><tr><th>Firmware</th><th>Valid frames decoded</th><th>Bad stops rejected</th><th>Short starts rejected</th></tr></thead><tbody>'''+table+'''</tbody></table></div>
<p class="scope">Primary matrix: all 256 byte values × three source-derived rates × 16 phases × two arming offsets. Framing controls use eight declared bytes. The stop-check mutation has 16 valid sanity cases and deliberately accepts malformed stop bits.</p></section>
<section><h2>Requirements chosen before testing</h2><p>The FT232R v2.15 datasheet specifies 3-Mbaud UART operation and an internal oscillator range of 11.98–12.02 MHz. The resulting constant-rate digital model uses 2.995, 3.000 and 3.005 Mbaud. The contract, baseline, repair and mutation were committed before simulation.</p>
<p>A frame must produce the correct public readback, finish paused without fault, and keep every protocol output disabled. Malformed frames must fault. The host loads and reads the program through public pins and does not assist during reception.</p>
<ul>
  <li><a href="https://www.ftdichip.cn/Support/Documents/DataSheets/ICs/DS_FT232R.pdf">Manufacturer datasheet</a></li>
  <li><a href="contract.json">Exact frozen contract</a></li>
  <li><a href="programs.json">Exact instruction words</a></li>
</ul></section>
<section><h2>Evidence and limits</h2><p>Independent RTL and model observations agree across the declared matrix. A deliberately shifted input boundary is rejected by the stimulus audit. A separate schedule calculation evaluates ideal constant-rate sampling margins over the published oscillator interval; inspect its assumptions in the analytical report.</p>
<p>This is single-frame command capture. The program pauses for host readback, so this is not sustained-stream reception. Constant per-bit spacing is a modeling assumption: the datasheet does not supply an edge-jitter bound. Picosecond rounding is checked for preserving the core's capture order.</p>
<p>No measured adapter interoperability, analog-pad, voltage-level, jitter, metastability or variable-synchronizer-latency claim follows. This result demonstrates a firmware witness; it supplies no all-program impossibility result or new verification theory.</p>
<details><summary>Reproduce and inspect</summary><pre>.venv/bin/python demo/uart-ft232r/run.py --output build/uart-ft232r-new</pre><ul>
  <li><a href="report.json">Aggregate evidence</a></li>
  <li><a href="rtl/report.json">Independent RTL</a></li>
  <li><a href="model/report.json">Instruction model</a></li>
  <li><a href="margins/report.json">Analytical margins</a></li>
  <li><a href="shifted/report.json">Mistimed-input control</a></li>
</ul><p>Local CPU tools only. Choose a fresh output directory; previous results are preserved.</p></details></section>
<footer>Source hashes, raw observations, exact programs, tool versions and controls accompany this completed run.</footer></main></html>'''
    (output/'index.html').write_text(page)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT):
        raise ValueError('Output must be inside this checkout')
    output.mkdir(parents=True, exist_ok=False)
    inputs = ['demo/uart-ft232r/run.py','experiments/uart_ft232r_probe.py',
              'experiments/uart_ft232r_validate.py','experiments/rtl/uart_ft232r_tb.v',
              'experiments/uart_ft232r_margins.py','experiments/uart_ft232r_programs.json',
              'experiments/uart_ft232r_contract.json','experiments/uart_ft232r_source.json',
              'docs/uart-ft232r-plan.md','src/project.v','src/programmable_output.v',
              'tools/program_timing.py','tools/spi_timing_contract.py','tools/protocol_program.py']
    report = dict(schema='uart-ft232r-demonstration-v1', status='running',
                  python=sys.version, platform=platform.platform(), commands={})
    started = time.monotonic()
    try:
        report['source_hashes'] = {p:sha(ROOT/p) for p in inputs}
        if (ROOT/'docs/uart-ft232r-plan.md').read_bytes() != subprocess.check_output(
                ['git','show',DECLARATION+':docs/uart-ft232r-plan.md'],cwd=ROOT):
            raise ValueError('Frozen experiment plan changed')
        for name in ('contract','programs','source'):
            path = ROOT/f'experiments/uart_ft232r_{name}.json'
            data = path.read_bytes()
            frozen = subprocess.check_output(['git','show',DECLARATION+':'+str(path.relative_to(ROOT))],cwd=ROOT)
            if data != frozen:
                raise ValueError('Frozen declaration changed: '+str(path))
            (output/(name+'.json')).write_bytes(data)
        report['declaration_commit'] = subprocess.check_output(['git','rev-parse',DECLARATION],cwd=ROOT,text=True).strip()
        report['measured_revision'] = subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
        contract = json.loads((output/'contract.json').read_text())
        expected = identities(contract)
        if len(expected) != contract['expected_rtl_cases']:
            raise ValueError('Contract matrix count disagrees with declared total')
        for label,script in (('model','experiments/uart_ft232r_probe.py'),
                             ('rtl','experiments/uart_ft232r_validate.py')):
            report['commands'][label] = run(script,output,label)
            child = json.loads((output/label/'report.json').read_text())
            if child['status'] != 'complete':
                raise ValueError(label+' did not produce a complete report')
            if label == 'model' and not child.get('all_event_rounding_audits_pass'):
                raise ValueError('Rational-time capture-order audit is incomplete')
            if label == 'rtl' and not child.get('rounding_audit',{}).get('passed'):
                raise ValueError('RTL rational-time capture-order audit is incomplete')
        model = read_rows(output/'model/observations.jsonl')
        rtl = read_rows(output/'rtl/observations.jsonl')
        compare(model,rtl,expected)
        report['groups'] = groups(rtl)
        report['agreement'] = dict(cases=len(expected),public_observations=True,
                                  waveform_events=True,pin_transitions=True,requirement_verdicts=True)
        report['commands']['margins'] = run('experiments/uart_ft232r_margins.py',output,'margins')
        margins = json.loads((output/'margins/report.json').read_text())
        if (margins['status'] != 'complete'
                or margins['images']['aligned7_repair']['classification'] != 'analytical_constant_baud_window_fit'
                or margins['images']['mutated_stop_check']['classification'] != 'missing_stop_validation'):
            raise ValueError('Analytical schedule checks do not support the stated interpretation')
        report['analytical_window_fit'] = True
        report['commands']['shifted'] = run('experiments/uart_ft232r_validate.py',output,'shifted',
                                           ('--stimulus-mutation',),allowed=(2,))
        shifted = json.loads((output/'shifted/report.json').read_text())
        shifted_rows = read_rows(output/'shifted/observations.jsonl')
        mutation = contract['stimulus_mutation']
        mutation_key = (mutation['image'],mutation['kind'],mutation['command'],mutation['rate'],
                        mutation['phase_sixteenths'],mutation['launch_offset_clocks'])
        if (shifted['status'] != 'waveform_error' or set(shifted_rows) != {mutation_key}
                or shifted_rows[mutation_key]['waveform_ok']
                or 'waveform' not in shifted_rows[mutation_key]['violations']):
            raise ValueError('Input mutation lacks an identified waveform rejection')
        if any(sha(ROOT/p) != h for p,h in report['source_hashes'].items()):
            raise ValueError('Source changed during the experiment')
        repair = report['groups']['aligned7_repair']
        control = report['groups']['mutated_stop_check']
        short_start = report['groups']['integer7']['short_start']
        report['repair_verified'] = all(g['passed']==g['cases'] for g in repair.values())
        report['baseline_short_start_verified'] = short_start['passed']==short_start['cases']
        report['controls_verified'] = (report['baseline_short_start_verified']
                                       and control['valid']['passed']==control['valid']['cases']
                                       and control['bad_stop']['passed']==0
                                       and all(row['violations']==['framing']
                                               and row['result']['paused'] and row['result']['running']
                                               and not row['result']['fault'] and not row['result']['done']
                                               and row['result']['readback']==row['command']
                                               for row in rtl.values()
                                               if row['image']=='mutated_stop_check' and row['kind']=='bad_stop'))
        report['shifted_input_rejected'] = True
        if not report['repair_verified'] or not report['controls_verified']:
            report['status'] = 'rejected'
            print('Candidate or controls failed; evidence retained:',output/'report.json')
            return 2
        failures = sorted(k for k,row in rtl.items() if k[0]=='integer7' and k[1]=='valid' and row['violations'])
        if failures:
            k=failures[0]
            report['example'] = dict(original=rtl[k],repair=rtl[('aligned7_repair',*k[1:])])
        report['status'] = 'complete'
        render(report,output)
    except (Exception, KeyboardInterrupt) as error:
        report.update(status='error',error=type(error).__name__+': '+str(error))
        raise
    finally:
        report['elapsed_seconds'] = time.monotonic()-started
        report['source_hashes_after_run'] = {p:sha(ROOT/p) for p in inputs if (ROOT/p).is_file()}
        report['artifacts'] = {str(p.relative_to(output)):sha(p) for p in sorted(output.rglob('*'))
                               if p.is_file() and p.name!='report.json'}
        report['child_reports'] = {str(p.relative_to(output)):sha(p) for p in sorted(output.rglob('report.json'))
                                  if p != output/'report.json'}
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print('Complete:',output/'index.html')
    return 0


if __name__ == '__main__':
    sys.exit(main())
