#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Stephen Ebert
"""Check core release/countdown properties without editing the design."""
import argparse
import csv
import difflib
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

CHECKS = {'stop': 'STOP', 'expiry': 'EXPIRY', 'paused': 'PAUSED', 'wait': 'WAIT', 'waitpin': 'WAITPIN'}
MUTATIONS = {
    'stop_changes_latch': ('stop', '                pins <= pins;', "                pins <= 4'h1;"),
    'fault_keeps_direction': ('expiry', "            directions <= 4'd0;\n            running <= 1'b0;\n            paused <= 1'b0;\n            done <= 1'b0;\n            fault <= 1'b1;", "            directions <= directions;\n            running <= 1'b0;\n            paused <= 1'b0;\n            done <= 1'b0;\n            fault <= 1'b1;"),
    'paused_skips_countdown': ('paused', "if (watchdog != 0) watchdog <= watchdog - 1'b1;", "if (watchdog != 0 && !paused) watchdog <= watchdog - 1'b1;"),
    'resume_skips_expiry': ('expiry', 'if (watchdog == 1) begin', 'if (watchdog == 1 && !resume_execution) begin'),
}
WITNESSES = ['stop_active', 'paused_expiry_with_host_writes', 'wait_expiry', 'waitpin_expiry', 'expiry_wins_resume', 'limit_reload_prevents_expiry']


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def command(cmd, cwd, log):
    started = time.monotonic()
    record = {'command': [str(x) for x in cmd], 'timeout_seconds': 120}
    try:
        result = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        data = result.stdout
        record['returncode'] = result.returncode
    except subprocess.TimeoutExpired as exc:
        data = exc.stdout or b''
        record['returncode'] = None
        record['timed_out'] = True
    Path(log).write_bytes(data)
    record['seconds'] = round(time.monotonic() - started, 4)
    record['log_sha256'] = digest(log)
    write_json(str(log) + '.command.json', record)
    return record, data.decode(errors='replace')


def tool_identity(path, args, out):
    path = Path(path).resolve()
    result, version = command([str(path)] + args, out, out / (path.name + '-version.log'))
    executable = path.parent.parent / 'libexec' / path.name
    identity = {'path': str(path), 'sha256': digest(path), 'version': version, 'version_returncode': result['returncode']}
    if executable.exists():
        identity['libexec'] = {'path': str(executable), 'sha256': digest(executable)}
    return identity


def instrument(core, properties):
    assert core.count('endmodule') == 1
    return core.replace('endmodule', properties + '\nendmodule')


def transition_job(name, check, core, properties, out, yosys, mutation=None):
    target = out / ('mutations' if mutation else 'proofs') / name
    target.mkdir(parents=True)
    original = core
    if mutation:
        old, new = mutation
        assert core.count(old) == 1, 'Mutation must change exactly one original source site'
        core = core.replace(old, new, 1)
        (target / 'mutation.diff').write_text(''.join(difflib.unified_diff(original.splitlines(True), core.splitlines(True), fromfile='original/flex_core.v', tofile='mutated/flex_core.v')))
    (target / 'design.v').write_text(core)
    model = instrument(core, properties)
    (target / 'model.v').write_text(model)
    (target / 'instrumentation.diff').write_text(''.join(difflib.unified_diff(core.splitlines(True), model.splitlines(True), fromfile='design.v', tofile='model.v')))
    shown = ['formal_valid', 'formal_condition', 'formal_pins', 'watchdog', 'wait_counter', 'pc', 'program_valid', 'instruction', 'input_sync']
    if check not in ('stop', 'expiry'):
        shown += ['formal_watchdog', 'formal_directions']
    script = '\n'.join([
        'read_verilog -formal -D CHECK_' + CHECKS[check] + ' model.v',
        'prep -top flex_core -flatten', 'chformal -lower', 'memory_map', 'opt', 'check -assert',
        'sat -seq 2 -set-init-def -set-def-inputs -prove-asserts -prove-skip 1 ' +
        ('-falsify' if mutation else '-verify') + ' -show-inputs -show-outputs ' +
        ' '.join('-show ' + x for x in shown) + ' -dump_vcd counterexample.vcd -dump_json counterexample.json',
    ]) + '\n'
    (target / 'job.ys').write_text(script)
    record, log = command([yosys, '-Q', '-T', '-s', 'job.ys'], target, target / 'yosys.log')
    marker = 'SAT proof finished - model found: FAIL!' if mutation else 'SAT proof finished - no model found: SUCCESS!'
    warnings = re.findall(r'^Warning:.*$', log, flags=re.MULTILINE)
    passed = record['returncode'] == 0 and marker in log and not warnings
    if mutation:
        passed = passed and (target / 'counterexample.vcd').exists() and (target / 'counterexample.json').exists()
        for signal in ['formal_valid', 'formal_condition']:
            passed = passed and bool(re.search(r'\n\s+2\s+\\' + signal + r'\s+1\s+', log))
    result = {'name': name, 'property': check, 'status': 'passed' if passed else 'failed',
              'kind': 'mutation_counterexample' if mutation else 'universal_binary_transition_proof',
              'expected_marker': marker, 'warnings': warnings, 'command': record, 'design_sha256': digest(target / 'design.v'),
              'model_sha256': digest(target / 'model.v'), 'script_sha256': digest(target / 'job.ys')}
    if mutation:
        result['counterexample_sha256'] = digest(target / 'counterexample.json') if (target / 'counterexample.json').exists() else None
        result['monitor_enabled_at_step'] = 2 if passed else None
    write_json(target / 'result.json', result)
    print(name + ': ' + result['status'], flush=True)
    return result


def audit_witness(path, scenario):
    rows = [{k: int(v) for k, v in row.items()} for row in csv.DictReader(path.open())]
    assert rows[0]['rst_n'] == 0 and rows[1]['rst_n'] == 0
    loaded = [(r['program_address'], r['program_data']) for r in rows if r['program_write']]
    final_word = [0xd000, 0xd000, 0x2fff, 0x8004, 0xd000, 0xe001][scenario]
    expected = [(0, 0x1000), (1, 0xb004), (2, 0xe001), (3, final_word)]
    if scenario == 5:
        expected += [(4, 0x3002)]
    assert loaded == expected
    assert sum(r['start'] for r in rows) == 1
    active = [r for r in rows if r['directions'] == 4 and r['pins'] == 0 and r['running']]
    assert active
    reloads = sum(b['watchdog'] == 256 and a['watchdog'] != 256 for a, b in zip(rows, rows[1:]))
    last = rows[-1]
    if scenario == 0:
        assert last['stop'] == 1 and rows[-2]['paused'] == 1
        assert last['directions'] == last['running'] == last['paused'] == last['fault'] == last['watchdog'] == 0
        assert last['pins'] == rows[-2]['pins'] == 0
    elif scenario == 5:
        assert reloads > 2 and len(rows) > 700
        assert not any(r['fault'] for r in rows)
        assert last['running'] and last['directions'] == 4 and last['watchdog'] > 1
    else:
        loaded_at = next(i for i, row in enumerate(rows) if row['watchdog'] == 256)
        countdown = rows[loaded_at:]
        assert len(countdown) == 257
        assert [row['watchdog'] for row in countdown] == list(range(256, -1, -1))
        assert rows[-2]['watchdog'] == 1 and last['fault'] == 1
        assert last['watchdog'] == last['directions'] == last['running'] == last['paused'] == 0
        assert last['pins'] == rows[-2]['pins'] == 0
        assert sum(r['fault'] for r in rows) == 1
        if scenario in (1, 4):
            assert any(r['paused'] for r in rows)
            assert last['write_tx'] == last['write_pc'] == last['write_count'] == 1
            assert last['resume'] == (scenario == 4)
        elif scenario == 2:
            assert rows[-2]['wait_counter'] > 0
        elif scenario == 3:
            assert rows[-2]['pc'] == 3 and rows[-2]['input_sync'] == 0
    return {'cycles': len(rows), 'program_words': [v for _, v in loaded], 'reloads_observed': reloads,
            'active_output_cycles': len(active), 'fault_cycles': sum(r['fault'] for r in rows),
            'final_pins': last['pins'], 'final_directions': last['directions'], 'final_watchdog': last['watchdog']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--output', required=True, type=Path)
    for tool in ['yosys', 'iverilog', 'vvp']:
        parser.add_argument('--' + tool, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        parser.error('Output must be new; earlier attempts are preserved')
    out.mkdir(parents=True)
    source = args.source.resolve()
    files = ['src/flex_core.v', 'LICENSE', 'NOTICE'] + [str(p.relative_to(source)) for p in sorted((source / 'experiments/formal_watchdog').glob('*')) if p.is_file()]
    for relative in files:
        target = out / 'source' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, target)
    manifest = {relative: digest(out / 'source' / relative) for relative in files}
    write_json(out / 'source-manifest.json', manifest)
    snapshot = out / 'source'
    exp = snapshot / 'experiments/formal_watchdog'
    plan = json.loads((exp / 'plan.json').read_text())
    freeze = json.loads((exp / 'plan-freeze.json').read_text())
    assert digest(exp / 'plan.json') == freeze['sha256']
    assert digest(snapshot / 'src/flex_core.v') == plan['core_sha256']
    identities = {name: tool_identity(getattr(args, name), ['-V'], out) for name in ['yosys', 'iverilog', 'vvp']}
    write_json(out / 'tools.json', identities)
    core = (snapshot / 'src/flex_core.v').read_text()
    properties = (exp / 'properties.v').read_text()
    proofs = [transition_job(name, name, core, properties, out, args.yosys) for name in CHECKS]
    mutations = [transition_job(name, spec[0], core, properties, out, args.yosys, spec[1:]) for name, spec in MUTATIONS.items()]
    witnesses = []
    for scenario, name in enumerate(WITNESSES):
        job = out / 'witnesses' / name
        job.mkdir(parents=True)
        compile_result, compile_log = command([args.iverilog, '-g2012', '-s', 'witness', '-P', 'witness.SCENARIO=' + str(scenario), '-o', 'simulation.vvp', str(snapshot / 'src/flex_core.v'), str(exp / 'witness.v')], job, job / 'compile.log')
        run_result, run_log = command([args.vvp, 'simulation.vvp'], job, job / 'simulation.log')
        passed = compile_result['returncode'] == run_result['returncode'] == 0 and 'WITNESS_PASS' in run_log
        audit = None
        error = None
        try:
            audit = audit_witness(job / 'edges.csv', scenario)
        except (AssertionError, ValueError, OSError) as exc:
            passed = False
            error = repr(exc)
        result = {'name': name, 'status': 'passed' if passed else 'failed', 'kind': 'public_core_control_RTL_witness', 'compile': compile_result, 'run': run_result, 'edge_audit': audit, 'audit_error': error, 'trace_sha256': digest(job / 'edges.csv') if (job / 'edges.csv').exists() else None}
        write_json(job / 'result.json', result)
        witnesses.append(result)
        print(name + ': ' + result['status'], flush=True)
    result = {'schema': 'flex-watchdog-formal-result-v1', 'status': 'passed' if all(x['status'] == 'passed' for x in proofs + mutations + witnesses) else 'failed',
              'baseline': plan['baseline'], 'core_sha256': plan['core_sha256'], 'plan_sha256': digest(exp / 'plan.json'),
              'source_manifest_sha256': digest(out / 'source-manifest.json'), 'tools_sha256': digest(out / 'tools.json'),
              'proof_kind': plan['proof_kind'], 'proofs': proofs, 'mutations': mutations, 'witnesses': witnesses, 'limits': plan['limits']}
    write_json(out / 'result.json', result)
    print('Result: ' + result['status'], flush=True)
    raise SystemExit(0 if result['status'] == 'passed' else 1)


if __name__ == '__main__':
    main()
