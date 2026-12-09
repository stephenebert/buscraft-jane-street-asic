#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore the formal supplement and check its recorded identities and outcomes.

This checks saved solver results; it does not execute a solver or prove RTL.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RTL = {
    'src/flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
    'src/flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
    'src/flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
}
SUCCESS = 'SAT proof finished - no model found: SUCCESS!'
COUNTEREXAMPLE = 'SAT proof finished - model found: FAIL!'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def relative(name):
    path = PurePosixPath(name)
    require(name and not path.is_absolute() and '..' not in path.parts
            and '\\' not in name and str(path) == name, 'Invalid path: ' + repr(name))
    return path


def snapshot(run):
    result = read(run / 'result.json')
    manifest = read(run / 'source-manifest.json')
    require(sha(run / 'source-manifest.json') == result['source_manifest_sha256'],
            'Source manifest differs')
    for name, expected in manifest.items():
        require(sha(run / 'source' / relative(name)) == expected, 'Source differs: ' + name)
    for name, expected in RTL.items():
        if name in manifest:
            require(manifest[name] == expected, 'Baseline RTL differs: ' + name)
    require(result['status'] == 'passed', 'Run did not pass')
    return result


def ownership(run):
    result = snapshot(run)
    require(result['schema'] == 'formal-ownership-result-v1', 'Wrong ownership record')
    require(result['source_sha256'] == RTL, 'Ownership baseline binding differs')
    require(set(RTL) <= set(read(run / 'source-manifest.json')),
            'Ownership snapshot is missing baseline RTL')
    require(set(result['controls']) == {'missing_conflict_gate', 'wrong_owner_bank'},
            'Incomplete ownership mutation controls')
    require(len(result['witnesses']) == 6, 'Incomplete ownership witnesses')
    require(sha(run / 'model-manifest.json') == result['model_manifest_sha256'],
            'Ownership model manifest differs')
    jobs = [(run / 'proof', result['proof'], 'Induction step proven: SUCCESS!')]
    for name, record in result['witnesses'].items():
        directory = run / 'witnesses' / relative(name)
        require((directory / 'witness.json').stat().st_size > 0, 'Missing model witness')
        jobs.append((directory, record, 'SAT solving finished - model found:'))
    for name, pair in result['controls'].items():
        require(set(pair) == {'baseline', name}, 'Missing matching baseline control')
        for variant, record in pair.items():
            directory = run / 'controls' / relative(name) / relative(variant)
            if variant != 'baseline':
                require((directory / 'counterexample.json').stat().st_size > 0,
                        'Missing ownership counterexample')
            jobs.append((directory, record, SUCCESS if variant == 'baseline' else COUNTEREXAMPLE))
    for directory, record, marker in jobs:
        log = directory / 'yosys.log'
        require(record['exit_code'] == 0 and not record['timeout'] and not record['warnings'],
                'Unsuccessful solver process: ' + str(directory))
        require(sha(log) == record['log_sha256'] and
                sha(directory / 'run.ys') == record['script_sha256'], 'Solver record differs')
        require(marker in log.read_text(), 'Missing solver outcome: ' + str(directory))
    proof_log = (run / 'proof/yosys.log').read_text()
    require('Base case for induction length 2 proven.' in proof_log, 'Missing induction base case')
    for variant, files in read(run / 'model-manifest.json').items():
        for name, expected in files.items():
            require(sha(run / 'models' / relative(variant) / relative(name)) == expected,
                    'Derived ownership model differs')
    return {'inductive_proofs': 1, 'bounded_model_witnesses': len(result['witnesses']),
            'detected_mutations': len(result['controls'])}


def watchdog(run):
    result = snapshot(run)
    require(result['schema'] == 'flex-watchdog-formal-result-v1', 'Wrong watchdog record')
    require(result['core_sha256'] == RTL['src/flex_core.v'], 'Watchdog baseline differs')
    require('src/flex_core.v' in read(run / 'source-manifest.json'),
            'Watchdog snapshot is missing the baseline core')
    require({r['name'] for r in result['proofs']} == {'stop', 'expiry', 'paused', 'wait', 'waitpin'},
            'Incomplete transition proofs')
    require({r['name'] for r in result['mutations']} == {
        'stop_changes_latch', 'fault_keeps_direction', 'paused_skips_countdown', 'resume_skips_expiry'},
        'Incomplete watchdog mutation controls')
    require(len(result['witnesses']) == 6, 'Incomplete core witnesses')
    require(sha(run / 'tools.json') == result['tools_sha256'], 'Watchdog tool identities differ')
    for category, key, marker in [('proofs', 'proofs', SUCCESS),
                                  ('mutations', 'mutations', COUNTEREXAMPLE)]:
        for record in result[key]:
            directory = run / category / relative(record['name'])
            command = record['command']
            log = directory / 'yosys.log'
            require(record['status'] == 'passed' and command['returncode'] == 0
                    and not command.get('timed_out'), 'Watchdog solver process failed')
            require(sha(log) == command['log_sha256'] and marker in log.read_text(),
                    'Watchdog solver outcome differs')
            for filename, field in [('design.v', 'design_sha256'), ('model.v', 'model_sha256'),
                                    ('job.ys', 'script_sha256')]:
                require(sha(directory / filename) == record[field], 'Watchdog input differs')
            if category == 'mutations':
                require(sha(directory / 'counterexample.json') == record['counterexample_sha256'],
                        'Mutation counterexample differs')
                for signal in ['formal_valid', 'formal_condition']:
                    require(re.search(r'\n\s+2\s+\\' + signal + r'\s+1\s+', log.read_text()),
                            'Mutation monitor was not active')
    for record in result['witnesses']:
        directory = run / 'witnesses' / relative(record['name'])
        require(record['status'] == 'passed' and record['compile']['returncode'] == 0
                and record['run']['returncode'] == 0, 'Core witness failed')
        require(sha(directory / 'edges.csv') == record['trace_sha256'], 'Core witness trace differs')
        require(sha(directory / 'simulation.log') == record['run']['log_sha256']
                and 'WITNESS_PASS' in (directory / 'simulation.log').read_text(),
                'Missing simulation witness outcome')
    return {'universal_transition_proofs': len(result['proofs']),
            'rtl_simulation_witnesses': len(result['witnesses']),
            'detected_mutations': len(result['mutations'])}


def verify(output, summary):
    require(summary['schema'] == 'formal-safety-evidence-v1', 'Wrong evidence schema')
    evidence = summary['evidence']
    archive = ROOT / relative(evidence['archive'])
    require(sha(archive) == evidence['sha256'] and archive.stat().st_size == evidence['bytes'],
            'Archive differs')
    with tarfile.open(archive, 'r:gz') as bundle:
        members = bundle.getmembers()
        names = [member.name for member in members]
        require(len(set(names)) == len(names), 'Duplicate archive paths')
        for member in members:
            require(member.isfile(), 'Non-file archive member')
            destination = output / relative(member.name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as source, destination.open('xb') as target:
                shutil.copyfileobj(source, target)
    inventory = read(output / 'inventory.json')
    require(sha(output / 'inventory.json') == evidence['inventory_sha256'], 'Inventory differs')
    require(set(inventory) | {'inventory.json'} == set(names)
            and len(inventory) == evidence['files'], 'Inventory members differ')
    for name, identity in inventory.items():
        path = output / relative(name)
        require(path.stat().st_size == identity['bytes'] and sha(path) == identity['sha256'],
                'Retained file differs: ' + name)
    require(set(summary['runs']) == {'ownership', 'ownership-replay', 'watchdog', 'watchdog-replay'},
            'Incomplete run inventory')
    for name, record in summary['runs'].items():
        run = output / name
        require(sha(run / 'result.json') == record['result_sha256'] and
                sha(run / 'source-manifest.json') == record['source_manifest_sha256'],
                'Run identity differs: ' + name)
    primary = {'ownership': ownership(output / 'ownership'), 'watchdog': watchdog(output / 'watchdog')}
    require(primary == summary['checks'], 'Check inventory differs from summary')
    replay = {'ownership': ownership(output / 'ownership-replay'),
              'watchdog': watchdog(output / 'watchdog-replay')}
    require(replay == primary, 'Saved-source replay outcomes differ')
    for name in primary:
        require(read(output / name / 'source-manifest.json') ==
                read(output / (name + '-replay') / 'source-manifest.json'),
                'Saved-source replay used different inputs')
    return {'schema': 'formal-safety-restoration-v1', 'status': 'passed',
            'archive_sha256': evidence['sha256'], 'files_verified': len(inventory),
            'checks': primary, 'saved_source_replays_checked': 2,
            'solver_executed': False, 'simulator_executed': False,
            'scope': 'File identities and saved solver/witness outcomes only; no new proof or physical qualification.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Fresh directory to keep the restored files')
    args = parser.parse_args()
    summary = read(ROOT / 'results/formal_safety.json')
    if args.output:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=False)
        result = verify(output, summary)
        (output / 'verification.json').write_text(json.dumps(result, indent=2) + '\n')
    else:
        with tempfile.TemporaryDirectory(prefix='formal-safety-') as directory:
            result = verify(Path(directory), summary)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
