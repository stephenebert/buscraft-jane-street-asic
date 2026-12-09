#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Recheck the current core with preserved formal assertions and recorded identities."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
PLAN_SHA256 = '94784efe123ac894deca5a6e67f763c4e2e3c994c9b917003dc31f92c9c85187'
GROUPS = ('formal_ownership', 'formal_watchdog', 'formal_followup')
OWN_WITNESSES = ('engine0_remap', 'engine1_remap', 'peer_conflict_rejection',
                 'duplicate_conflict_rejection', 'shared_input_alias', 'ownership_handoff')
OWN_MUTANTS = ('missing_conflict_gate', 'wrong_owner_bank')
WATCH_PROOFS = ('stop', 'expiry', 'paused', 'wait', 'waitpin')
WATCH_MUTANTS = ('stop_changes_latch', 'fault_keeps_direction', 'paused_skips_countdown', 'resume_skips_expiry')
WATCH_WITNESSES = ('stop_active', 'paused_expiry_with_host_writes', 'wait_expiry', 'waitpin_expiry', 'expiry_wins_resume', 'limit_reload_prevents_expiry')
FOLLOWUP = {'loader_gating': ('baseline', 'resume_without_pause', 'write_without_staging'),
            'ownership_induction': ('baseline', 'missing_conflict_gate', 'wrong_owner_bank'),
            'stopped_core_closure': ('baseline', 'resume_restarts_core')}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def save(path, value):
    Path(path).write_bytes(encode(value))


def plan():
    path = Path(__file__).with_name('plan.json')
    require(sha(path) == PLAN_SHA256, 'prospective plan changed')
    return read(path)


def verify_sources(source, expected):
    for name, digest in expected.items():
        path = source / name
        require(path.is_file() and not path.is_symlink() and sha(path) == digest,
                'source binding mismatch: ' + name)


def adapt(original, current, specification):
    """Change identity fields only. Properties, solver scripts and witnesses stay intact."""
    paths = {group: 'experiments/' + group + '/plan.json' for group in GROUPS}
    ownership = read(original / paths['formal_ownership'])
    ownership['baseline'] = specification['source_commit']
    ownership['source_sha256'] = {name: sha(current / name) for name in ownership['source_sha256']}
    save(current / paths['formal_ownership'], ownership)
    (current / 'experiments/formal_ownership/plan.sha256').write_text(sha(current / paths['formal_ownership']) + '  plan.json\n')
    watchdog = read(original / paths['formal_watchdog'])
    watchdog['baseline'] = specification['source_commit']
    watchdog['core_sha256'] = specification['current_rtl_sha256']['src/flex_core.v']
    save(current / paths['formal_watchdog'], watchdog)
    freeze = read(original / 'experiments/formal_watchdog/plan-freeze.json')
    freeze['sha256'] = sha(current / paths['formal_watchdog'])
    save(current / 'experiments/formal_watchdog/plan-freeze.json', freeze)
    followup = read(original / paths['formal_followup'])
    followup['baseline'] = specification['source_commit']
    followup['reviewed_head'] = specification['source_commit']
    followup['original_inputs_sha256'] = {name: sha(current / name) for name in followup['original_inputs_sha256']}
    save(current / paths['formal_followup'], followup)
    (current / 'experiments/formal_followup/plan.sha256').write_text(sha(current / paths['formal_followup']) + '  plan.json\n')


def validate_adaptations(original, current, specification):
    allowed = {'formal_ownership': ('baseline', 'source_sha256'),
               'formal_watchdog': ('baseline', 'core_sha256'),
               'formal_followup': ('baseline', 'reviewed_head', 'original_inputs_sha256')}
    for group, keys in allowed.items():
        relative = 'experiments/' + group + '/plan.json'
        before, after = read(original / relative), read(current / relative)
        for key in keys:
            before.pop(key, None)
            after.pop(key, None)
        require(before == after, 'non-identity plan change: ' + group)
    # Regenerate the expected identity files in a temporary directory, without importing runners.
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        expected = Path(directory) / 'source'
        shutil.copytree(original, expected)
        adapt(original, expected, specification)
        expected_hashes = {str(p.relative_to(expected)): sha(p) for p in expected.rglob('*') if p.is_file()}
        actual_hashes = {str(p.relative_to(current)): sha(p) for p in current.rglob('*') if p.is_file()}
        require(expected_hashes == actual_hashes, 'adapted snapshot changed outside exact identity rewrite')


def tool_files(tools):
    result = {}
    for name, path in tools.items():
        path = Path(path).resolve()
        require(path.is_file(), 'missing tool: ' + name)
        result[str(path)] = sha(path)
        libexec = path.parent.parent / 'libexec' / name
        if libexec.is_file():
            result[str(libexec)] = sha(libexec)
    return result


def prepare(source, output, tools):
    specification = plan()
    require(not output.exists(), 'output must be new; earlier attempts are preserved')
    expected = {**specification['current_rtl_sha256'], **specification['inherited_files_sha256'],
                **specification['new_files_sha256']}
    verify_sources(source, expected)
    output.mkdir(parents=True)
    original = output / 'original-source'
    for name in sorted(expected):
        target = original / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    for name in ('run.py', 'plan.json', 'README.md'):
        target = original / 'experiments/formal_current40' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(__file__).with_name(name), target)
    current = output / 'source'
    shutil.copytree(original, current)
    adapt(original, current, specification)
    validate_adaptations(original, current, specification)
    differences = []
    for path in sorted(original.rglob('*')):
        if not path.is_file():
            continue
        name = str(path.relative_to(original))
        changed = current / name
        if sha(path) != sha(changed):
            differences.append({'path': name, 'before_sha256': sha(path), 'after_sha256': sha(changed),
                'diff': ''.join(difflib.unified_diff(path.read_text().splitlines(True), changed.read_text().splitlines(True), fromfile='original/' + name, tofile='adapted/' + name))})
    require(len(differences) == 6, 'expected exactly six identity files')
    save(output / 'adaptations.json', {'changes': differences, 'assertions_scripts_and_witnesses_changed': False})
    manifest = {str(p.relative_to(original)): sha(p) for p in original.rglob('*') if p.is_file()}
    save(output / 'source-manifest.json', manifest)
    save(output / 'plan.json', specification)
    receipt = {'schema': 'formal-current40-preparation-v1', 'source_commit': specification['source_commit'],
        'source_root': str(source), 'plan_sha256': sha(output / 'plan.json'),
        'original_source_manifest_sha256': sha(output / 'source-manifest.json'),
        'adaptations_sha256': sha(output / 'adaptations.json'),
        'tools': {name: str(Path(path).resolve()) for name, path in tools.items()}, 'tool_files_sha256': tool_files(tools)}
    save(output / 'prepared.json', receipt)
    return receipt


def check_prepared(output):
    specification = plan()
    require(read(output / 'plan.json') == specification, 'prepared plan differs')
    prepared = read(output / 'prepared.json')
    require(prepared['plan_sha256'] == sha(output / 'plan.json') and prepared['original_source_manifest_sha256'] == sha(output / 'source-manifest.json'), 'preparation manifest changed')
    expected = {**specification['current_rtl_sha256'], **specification['inherited_files_sha256'], **specification['new_files_sha256']}
    verify_sources(output / 'original-source', expected)
    manifest = read(output / 'source-manifest.json')
    verify_sources(output / 'original-source', manifest)
    require(manifest['experiments/formal_current40/run.py'] == sha(Path(__file__)), 'orchestrator differs from prepared source')
    require(prepared['adaptations_sha256'] == sha(output / 'adaptations.json'), 'adaptation receipt changed')
    validate_adaptations(output / 'original-source', output / 'source', specification)
    return specification, prepared


def successful_log(path, marker):
    text = path.read_text()
    require(marker in text and not any(line.startswith('Warning:') for line in text.splitlines()), 'missing success or warning in ' + str(path))


def verify(output):
    specification, prepared = check_prepared(output)
    inv = read(output / 'execution.json')
    require(set(inv) == {'ownership', 'watchdog', 'followup', 'byte'}, 'missing execution group')
    for name, entry in inv.items():
        require(entry['exit_code'] == 0 and sha(output / (name + '.log')) == entry['log_sha256'], 'execution failed or log changed: ' + name)
    o = read(output / 'ownership/result.json')
    require(o['status'] == o['proof']['status'] == 'passed', 'ownership proof failed')
    require(set(o['witnesses']) == set(OWN_WITNESSES) and set(o['controls']) == set(OWN_MUTANTS), 'ownership inventory differs')
    successful_log(output / 'ownership/proof/yosys.log', 'Induction step proven: SUCCESS!')
    for name, job in o['witnesses'].items():
        require(job['status'] == 'reached', 'ownership witness failed: ' + name)
    for name, jobs in o['controls'].items():
        require(set(jobs) == {'baseline', name} and all(x['status'] == 'passed' for x in jobs.values()), 'ownership control differs')
    w = read(output / 'watchdog/result.json')
    require(w['status'] == 'passed', 'watchdog group failed')
    for key, names in [('proofs', WATCH_PROOFS), ('mutations', WATCH_MUTANTS), ('witnesses', WATCH_WITNESSES)]:
        require(len(w[key]) == len(names) and {x['name'] for x in w[key]} == set(names) and all(x['status'] == 'passed' for x in w[key]), 'watchdog inventory failed: ' + key)
    f = read(output / 'followup/result.json')
    require(f['status'] == 'passed' and set(f['jobs']) == set(FOLLOWUP), 'followup inventory differs')
    for group, names in FOLLOWUP.items():
        require(set(f['jobs'][group]) == set(names) and all(x['status'] == 'passed' for x in f['jobs'][group].values()), 'followup failed: ' + group)
    byte = read(output / 'byte/result.json')
    require(byte['status'] == 'passed' and all(byte[name]['status'] == 'passed' for name in ['proof', 'mutation', 'witness']), 'byte watchdog checks failed')
    require(byte['core_sha256'] == specification['current_rtl_sha256']['src/flex_core.v'], 'byte core differs')
    require(byte['witness']['observation']['period_ps'] == 25000, 'byte witness clock differs')
    verify_sources(output, read(output / 'evidence-manifest.json'))
    return {'schema': 'formal-current40-result-v1', 'status': 'passed', 'source_commit': specification['source_commit'],
        'current_rtl_sha256': specification['current_rtl_sha256'], 'plan_sha256': sha(output / 'plan.json'),
        'evidence_manifest_sha256': sha(output / 'evidence-manifest.json'),
        'inherited': {'proofs': 9, 'witnesses': 12, 'mutation_controls': 11},
        'additive_byte_checks': {'proofs': 1, 'witnesses': 1, 'mutation_controls': 1},
        'clock_scope': specification['clock_scope'], 'limits': specification['limits']}


def run(output):
    specification, prepared = check_prepared(output)
    require(not (output / 'started.json').exists(), 'run already attempted; prepare a new output to retry')
    require(tool_files(prepared['tools']) == prepared['tool_files_sha256'], 'tool bytes changed')
    source = output / 'source'
    commands = {}
    for group, folder in [('ownership','formal_ownership'),('watchdog','formal_watchdog'),('followup','formal_followup'),('byte','formal_current40')]:
        script = 'byte_checks.py' if group == 'byte' else 'run.py'
        command = [sys.executable, '-I', '-B', str(source / 'experiments' / folder / script), '--source', str(source), '--output', str(output / group), '--yosys', prepared['tools']['yosys']]
        if group in ('watchdog','byte'):
            command.extend(['--iverilog',prepared['tools']['iverilog'],'--vvp',prepared['tools']['vvp']])
        commands[group] = command
    save(output / 'started.json', {'commands': commands, 'mode': 'all inherited defaults; additive byte checks'})
    executions = {}
    try:
        for group, command in commands.items():
            with (output / (group + '.log')).open('xb') as log:
                result = subprocess.run(command, cwd=source, stdout=log, stderr=subprocess.STDOUT)
            executions[group] = {'command': command, 'exit_code': result.returncode, 'log_sha256':sha(output / (group+'.log'))}
            save(output / 'execution.json', executions)
            print(group, result.returncode, flush=True)
        check_prepared(output)
        evidence = {str(p.relative_to(output)): sha(p) for p in sorted(output.rglob('*')) if p.is_file() and p.name not in ('evidence-manifest.json',) and p != output / 'result.json'}
        save(output / 'evidence-manifest.json', evidence)
        result = verify(output)
    except Exception as exc:
        result = {'schema':'formal-current40-result-v1','status':'failed','error':repr(exc),'executions':executions,'limits':specification['limits']}
    save(output / 'result.json', result)
    return result


def main():
    require(__debug__, 'Python optimization disables inherited assertions; rerun without -O')
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='mode', required=True)
    prepare_parser = sub.add_parser('prepare')
    prepare_parser.add_argument('--source',type=Path,default=ROOT)
    prepare_parser.add_argument('--output',type=Path,required=True)
    for name in ('yosys','iverilog','vvp'):
        prepare_parser.add_argument('--'+name,type=Path,required=True)
    for name in ('run','verify'):
        sub.add_parser(name).add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    if args.mode == 'prepare':
        result = prepare(args.source.resolve(), args.output.resolve(), {name:getattr(args,name) for name in ('yosys','iverilog','vvp')})
    else:
        result = (run if args.mode == 'run' else verify)(args.output.resolve())
    print(json.dumps(result,indent=2))
    return 1 if result.get('status') == 'failed' else 0


if __name__ == '__main__':
    raise SystemExit(main())
