#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run temporal ownership checks on snapshotted flex-v3 sources."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def execute(yosys, attempt, script, timeout=120):
    attempt.mkdir(parents=True, exist_ok=False)
    (attempt / 'run.ys').write_text(script)
    started = time.monotonic()
    try:
        proc = subprocess.run([str(yosys), '-Q', '-T', '-s', 'run.ys'], cwd=attempt,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout)
        output = proc.stdout.decode(errors='replace')
        code, timedout = proc.returncode, False
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or b'').decode(errors='replace')
        code, timedout = None, True
    (attempt / 'yosys.log').write_text(output)
    record = {'exit_code': code, 'wall_seconds': round(time.monotonic()-started, 3),
              'timeout': timedout, 'script_sha256': sha(attempt / 'run.ys'),
              'log_sha256': sha(attempt / 'yosys.log'),
              'warnings': [line for line in output.splitlines() if 'Warning:' in line]}
    save(attempt / 'execution.json', record)
    return record, output


def instrument(source, variant):
    top = (source / 'src/flex_top.v').read_text()
    loader = (source / 'src/flex_loader.v').read_text()
    if variant == 'missing_conflict_gate':
        old = 'if (running || loader_error || route_conflict)'
        assert loader.count(old) == 1
        loader = loader.replace(old, 'if (running || loader_error)')
    if variant == 'wrong_owner_bank':
        old = 'route_owners[63:32] <= decoded_owners(route_shadow[31:16]);'
        assert top.count(old) == 1
        top = top.replace(old, 'route_owners[63:32] <= decoded_owners(route_shadow[15:0]);')
    old = '.clk(clk), .rst_n(qualified_rst_n), .enable(ena),\n            .request'
    assert top.count(old) == 1
    top = top.replace(old, '.formal_command(formal_commands[engine]),\n            ' + old)
    old = '    input wire clk, rst_n, enable, request,'
    assert loader.count(old) == 1
    loader = loader.replace(old, '    output wire formal_command,\n' + old)
    top = top.replace('endmodule', (source / 'experiments/formal_ownership/top_properties.vh').read_text() + '\nendmodule')
    loader = loader.replace('endmodule', (source / 'experiments/formal_ownership/loader_properties.vh').read_text() + '\nendmodule')
    return top, loader


def write_model(source, model, variant):
    model.mkdir(parents=True)
    top, loader = instrument(source, variant)
    (model / 'flex_top.v').write_text(top)
    (model / 'flex_loader.v').write_text(loader)
    shutil.copy2(source / 'experiments/formal_ownership/core_abstract.v', model / 'core_abstract.v')
    return {p.name: sha(p) for p in model.iterdir() if p.is_file()}


def setup_script(model, covers=False):
    script = f'''read_verilog -formal -sv {model}/flex_top.v {model}/flex_loader.v {model}/core_abstract.v
hierarchy -check -top tt_um_stephen_ebert_flex
prep -top tt_um_stephen_ebert_flex -flatten
check -assert
async2sync
opt_clean
check -assert
'''
    if covers:
        script += 'chformal -assert -remove\nopt_clean\n'
    return script


def transactions(engine, operations):
    """One initial reset then valid request toggles, held for five sampled steps."""
    vectors = [{'rst_n': 0 if i == 0 else 1, 'ena': 1, 'ui_in': 0} for i in range(7)]
    request = 0

    def nibble(transport, value):
        nonlocal request
        request ^= 1
        byte = (value << 4) | (engine << 3) | (transport << 1) | request
        vectors.extend([{'rst_n': 1, 'ena': 1, 'ui_in': byte} for _ in range(5)])

    def byte(value, operation):
        nibble(0, value & 15)
        nibble(1, value >> 4)
        nibble(2, operation)

    for operation in operations:
        if operation[0] == 'engine':
            engine = operation[1]
        elif operation[0] == 'route':
            byte(operation[2], 1)
            byte(0x10 + operation[1], 3)
        elif operation[0] == 'commit':
            byte(0x14, 3)
        else:
            raise ValueError(operation)
    vectors.extend([dict(vectors[-1]) for _ in range(3)])
    return vectors


def constraints(vectors, directions=0):
    lines = [f'-seq {len(vectors)} -set-assumes -set formal_status 0 -set directions {directions}']
    for i, vec in enumerate(vectors, 1):
        for name, value in vec.items():
            lines.append(f'-set-at {i} {name} {value}')
    return ' '.join(lines)


def run_witness(yosys, out, model, name, vectors, target, directions=0):
    attempt = out / 'witnesses' / name
    script = setup_script(model, covers=True)
    script += 'sat ' + constraints(vectors, directions) + f' -set-at {len(vectors)} {target} 1 -show-ports -show route_active -show route_shadow -show route_owners -show route_commit -show formal_status -show directions -show {target} -dump_vcd witness.vcd -dump_json witness.json\n'
    record, log = execute(yosys, attempt, script)
    save(attempt / 'host-vectors.json', vectors)
    record.update({'kind': 'bounded_reachability_in_routing_loader_abstraction', 'steps': len(vectors), 'target': target,
                   'directions': directions, 'status': 'reached' if record['exit_code'] == 0 and
                   not record['warnings'] and 'SAT solving finished - model found:' in log else 'failed_or_inconclusive'})
    save(attempt / 'result.json', record)
    return record


def run_control(yosys, out, models, name, vectors):
    results = {}
    for variant in ['baseline', name]:
        attempt = out / 'controls' / name / variant
        script = setup_script(models[variant], covers=True)
        script += 'sat ' + constraints(vectors) + ' -prove formal_unique 1 -prove formal_decode 1 ' + ('-verify' if variant == 'baseline' else '-falsify') + ' -show-ports -show route_active -show route_shadow -show route_owners -show route_commit -show formal_unique -show formal_decode -dump_vcd counterexample.vcd -dump_json counterexample.json\n'
        record, log = execute(yosys, attempt, script)
        save(attempt / 'host-vectors.json', vectors)
        marker = 'SAT proof finished - no model found: SUCCESS!' if variant == 'baseline' else 'SAT proof finished - model found: FAIL!'
        record.update({'kind': 'bounded_bug_control', 'steps': len(vectors),
            'expected': 'proof_success' if variant == 'baseline' else 'counterexample',
            'status': 'passed' if record['exit_code'] == 0 and not record['warnings'] and marker in log else 'failed_or_inconclusive'})
        save(attempt / 'result.json', record)
        results[variant] = record
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--yosys', required=True, type=Path)
    p.add_argument('--source', type=Path, default=REPO,
                   help='Source checkout or archived source snapshot')
    p.add_argument('--mode', choices=['proof', 'all'], default='all')
    a = p.parse_args()
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = out / 'source'
    source.mkdir()
    a.source = a.source.resolve()
    paths = ['src/flex_top.v', 'src/flex_loader.v', 'src/flex_core.v']
    paths += [str(x.relative_to(a.source)) for x in (a.source / 'experiments/formal_ownership').glob('*') if x.is_file()]
    for name in sorted(paths):
        dest = source / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(a.source / name, dest)
    save(out / 'source-manifest.json', {name: sha(source / name) for name in sorted(paths)})
    plan_file = source / 'experiments/formal_ownership/plan.json'
    plan = json.loads(plan_file.read_text())
    if sha(plan_file) != (source / 'experiments/formal_ownership/plan.sha256').read_text().split()[0]:
        raise ValueError('Frozen plan digest mismatch')
    for name, digest in plan['source_sha256'].items():
        if sha(source / name) != digest:
            raise ValueError('Baseline mismatch ' + name)
    yosys = a.yosys.resolve()
    executable = yosys.parent.parent / 'libexec/yosys'
    tool = {'path': str(yosys), 'sha256': sha(yosys), 'version': subprocess.check_output([str(yosys), '-V'], text=True).strip()}
    if executable.exists():
        tool['libexec'] = {'path': str(executable), 'sha256': sha(executable)}
    save(out / 'tool.json', tool)
    variants = ['baseline'] + (['missing_conflict_gate', 'wrong_owner_bank'] if a.mode == 'all' else [])
    models = {v: out / 'models' / v for v in variants}
    model_hashes = {v: write_model(source, models[v], v) for v in variants}
    save(out / 'model-manifest.json', model_hashes)
    script = setup_script(models['baseline']) + 'sat -seq 2 -tempinduct -maxsteps 12 -timeout 100 -set-assumes -prove-asserts -verify -show-ports -show route_active -show route_owners -show route_commit -dump_vcd counterexample.vcd -dump_json counterexample.json\n'
    record, log = execute(yosys, out / 'proof', script)
    record['kind'] = 'unbounded_temporal_induction_with_base_case'
    record['status'] = 'passed' if record['exit_code'] == 0 and not record['warnings'] and 'Induction step proven: SUCCESS!' in log else 'failed_or_inconclusive'
    record['base_cases_proven'] = [int(n) for n in re.findall(r'Base case for induction length (\d+) proven', log)]
    result = {'schema': 'formal-ownership-result-v1', 'status': record['status'], 'proof': record,
        'tool': tool, 'source_sha256': plan['source_sha256'], 'plan_sha256': sha(plan_file),
        'source_manifest_sha256': sha(out / 'source-manifest.json'),
        'model_manifest_sha256': sha(out / 'model-manifest.json'),
        'assumptions': ['rst_n=0 on initial formal sample only'],
        'abstraction': 'Core outputs are unconstrained each formal step. Actual top, both loaders, reset, engine select, descriptor/ownership registers retained.',
        'limits': ['digital sampled cycles using async2sync; no delays or CDC/metastability proof', 'core implementation/watchdog not proved by this supplement', 'covers establish routing/loader reachability; stopped core plus all DIR bits set is conservative input-only-mask stress, not full-core firmware reachability', 'reachable witnesses constrain a valid public host sequence and stopped core status; induction does not'],
        'witnesses': {}, 'controls': {}}
    save(out / 'result.json', result)
    if a.mode == 'all' and record['status'] == 'passed':
        specs = [
            ('engine0_remap', 0, [('route', 0, 4), ('commit',)], 'formal_nondefault0', 0),
            ('engine1_remap', 1, [('route', 0, 0), ('commit',)], 'formal_nondefault1', 0),
            ('peer_conflict_rejection', 0, [('route', 0, 12), ('commit',)], 'formal_seen_peer_rejection', 0),
            ('duplicate_conflict_rejection', 0, [('route', 1, 8), ('commit',)], 'formal_seen_duplicate_rejection', 0),
            ('shared_input_alias', 0, [('route', 0, 4), ('route', 1, 4), ('commit',)], 'formal_alias', 255),
            ('ownership_handoff', 1, [('route', 0, 4), ('commit',), ('engine', 0), ('route', 0, 12), ('commit',)], 'formal_handoff', 0)]
        for name, engine, operations, target, directions in specs:
            result['witnesses'][name] = run_witness(yosys, out, models['baseline'], name, transactions(engine, operations), target, directions)
            save(out / 'result.json', result)
            print(name, result['witnesses'][name]['status'], flush=True)
        for name, engine, operations in [
            ('missing_conflict_gate', 0, [('route', 0, 12), ('commit',)]),
            ('wrong_owner_bank', 1, [('route', 0, 0), ('commit',)])]:
            result['controls'][name] = run_control(yosys, out, models, name, transactions(engine, operations))
            save(out / 'result.json', result)
            print(name, {k:v['status'] for k,v in result['controls'][name].items()}, flush=True)
        all_ok = all(v['status']=='reached' for v in result['witnesses'].values()) and all(v['status']=='passed' for pair in result['controls'].values() for v in pair.values())
        result['status'] = 'passed' if all_ok else 'failed_or_inconclusive'
    save(out / 'result.json', result)
    print(json.dumps({'status':result['status'], 'proof':record}, indent=2))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
