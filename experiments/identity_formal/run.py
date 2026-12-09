#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reuse exact ownership properties, with only candidate identity/new-port adaptation."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from tools.reproduction_inputs import executable, source_commit
YOSYS = Path('yosys')
EXPECTED_WITNESSES = {'engine0_remap', 'engine1_remap', 'peer_conflict_rejection',
                      'duplicate_conflict_rejection', 'shared_input_alias', 'ownership_handoff'}
EXPECTED_CONTROLS = {'missing_conflict_gate', 'wrong_owner_bank'}
RTL = ('src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v')
ADAPTED = {'experiments/formal_ownership/core_abstract.v',
           'experiments/formal_ownership/plan.json', 'experiments/formal_ownership/plan.sha256'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def adapt_stub(original):
    replacements = (
        (' output wire running, paused, done, fault\n',
         ' output wire running, paused, done, fault,\n output wire [15:0] program_read_data,\n output wire program_read_valid\n'),
        (' (* anyseq *) reg [19:0] formal_outputs;', ' (* anyseq *) reg [36:0] formal_outputs;'),
        (' assign {pins, directions, received, running, paused, done, fault} = formal_outputs;',
         ' assign {program_read_data, program_read_valid, pins, directions, received, running, paused, done, fault} = formal_outputs;'))
    for old, new in replacements:
        require(original.count(old) == 1, 'unexpected original core abstraction')
        original = original.replace(old, new)
    return original


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--yosys', type=Path, default=YOSYS)
    args = parser.parse_args()
    require(sys.flags.optimize == 0, 'inherited runner requires Python assertions; do not use -O')
    args.yosys = executable(args.yosys)
    output = args.output.resolve(); output.mkdir(parents=True, exist_ok=False)
    original = output / 'original-source'; original.mkdir()
    report = dict(schema='identity-ownership-formal-v1', status='running',
                  source_base_commit=source_commit(ROOT),
                  assumptions=['Only initial sampled reset for induction; all subsequent host/enable/reset and 37 abstract core outputs unconstrained.'],
                  limits=['Sampled digital ownership/route invariants only; core implementation replaced by unconstrained outputs.',
                          'No complete-chip, instruction-memory, firmware, CDC, pad-transient, timing or board proof.'])
    try:
        specification = json.loads((HERE / 'plan.json').read_text())
        require(sha(HERE / 'plan.json') == (HERE / 'plan.sha256').read_text().split()[0], 'candidate plan digest mismatch')
        retained = ROOT / 'hardware/build3'
        inputs = {name: (retained if name in RTL and retained.is_dir() else ROOT) / name
                  for name in specification['source_sha256']}
        for name, digest in specification['source_sha256'].items():
            require(sha(inputs[name]) == digest, 'candidate/inherited source changed: ' + name)
            dest = original / name; dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(inputs[name], dest)
        dest = original / 'tools/reproduction_inputs.py'
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'tools/reproduction_inputs.py', dest)
        for name in ('run.py', 'PLAN.md', 'plan.json', 'plan.sha256'):
            dest = original / 'experiments/identity_formal' / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / name, dest)
        report['source_sha256'] = {str(p.relative_to(original)): sha(p) for p in original.rglob('*') if p.is_file()}
        source = output / 'adapted-source'; shutil.copytree(original, source)
        inherited = 'experiments/formal_ownership/'
        before = json.loads((source / (inherited + 'plan.json')).read_text())
        require(sha(source / (inherited + 'plan.json')) == (source / (inherited + 'plan.sha256')).read_text().split()[0], 'inherited frozen plan digest mismatch')
        after = dict(before)
        after['baseline'] = 'identity-readback candidate on ' + (report['source_base_commit'] or 'exported source; see source_sha256')
        after['source_sha256'] = {name: sha(source / name) for name in RTL}
        save(source / (inherited + 'plan.json'), after)
        (source / (inherited + 'plan.sha256')).write_text(sha(source / (inherited + 'plan.json')) + '  plan.json\n')
        stub = source / (inherited + 'core_abstract.v')
        stub.write_text(adapt_stub((original / (inherited + 'core_abstract.v')).read_text()))
        changes = []
        for old in original.rglob('*'):
            if not old.is_file():
                continue
            name = str(old.relative_to(original)); new = source / name
            if sha(old) != sha(new):
                require(name in ADAPTED, 'unexpected adaptation: ' + name)
                changes.append(dict(path=name, before_sha256=sha(old), after_sha256=sha(new),
                                    diff=''.join(difflib.unified_diff(old.read_text().splitlines(True), new.read_text().splitlines(True), fromfile='original/' + name, tofile='adapted/' + name))))
        require({change['path'] for change in changes} == ADAPTED, 'adaptation inventory mismatch')
        before.pop('baseline'); before.pop('source_sha256')
        after.pop('baseline'); after.pop('source_sha256')
        require(before == after, 'inherited proof plan changed beyond source binding')
        save(output / 'adaptations.json', dict(changes=changes, properties_scripts_witnesses_mutations_changed=False,
                                              core_abstract_outputs='37 independent anyseq bits, including program_read_data and program_read_valid'))
        adapted_hashes = {str(p.relative_to(source)): sha(p) for p in source.rglob('*') if p.is_file()}
        save(output / 'adapted-source-manifest.json', adapted_hashes)
        command = [sys.executable, '-B', str(source / (inherited + 'run.py')), '--source', str(source),
                   '--output', str(output / 'qualification'), '--yosys', str(args.yosys), '--mode', 'all']
        report['command'] = command
        save(output / 'result.json', report)
        with (output / 'runner.log').open('w') as log:
            result = subprocess.run(command, cwd=ROOT, text=True, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
        report['exit_code'] = result.returncode
        require(result.returncode == 0, 'inherited formal runner failed; logs retained')
        qualified = json.loads((output / 'qualification/result.json').read_text())
        require(qualified['status'] == 'passed' and qualified['proof']['status'] == 'passed', 'joint induction did not pass')
        require(bool(qualified['proof']['base_cases_proven']), 'no checked base case')
        require(set(qualified['witnesses']) == EXPECTED_WITNESSES, 'witness inventory changed')
        require(all(r['status'] == 'reached' for r in qualified['witnesses'].values()), 'witness failed')
        require(set(qualified['controls']) == EXPECTED_CONTROLS, 'control inventory changed')
        for name, pair in qualified['controls'].items():
            require(set(pair) == {'baseline', name} and all(r['status'] == 'passed' for r in pair.values()), 'paired bug control failed')
        require(qualified['source_sha256'] == {name: sha(source / name) for name in RTL}, 'qualified RTL binding differs')
        require(all(sha(source / name) == digest for name, digest in adapted_hashes.items()), 'adapted sources changed during proof')
        require(all(sha(path) == specification['source_sha256'][name] for name, path in inputs.items()), 'checkout sources changed during proof')
        report.update(status='passed', proof=qualified['proof'], witnesses=qualified['witnesses'], controls=qualified['controls'],
                      actual_rtl_sha256=qualified['source_sha256'], tool=qualified['tool'],
                      qualification_sha256=sha(output / 'qualification/result.json'),
                      adaptations_sha256=sha(output / 'adaptations.json'),
                      adapted_source_manifest_sha256=sha(output / 'adapted-source-manifest.json'))
    except BaseException as error:
        report['status'] = 'failed'; report['error'] = repr(error)
        raise
    finally:
        save(output / 'result.json', report)
    print(json.dumps({'status': report['status'], 'base_cases': report['proof']['base_cases_proven'],
                      'witnesses': len(report['witnesses']), 'paired_controls': len(report['controls'])}))


if __name__ == '__main__':
    main()
