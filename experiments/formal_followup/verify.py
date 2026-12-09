#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore and audit saved formal results. Does not execute a solver."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = {
    'ownership_induction': {'baseline', 'missing_conflict_gate', 'wrong_owner_bank'},
    'loader_gating': {'baseline', 'resume_without_pause', 'write_without_staging'},
    'stopped_core_closure': {'baseline', 'resume_restarts_core'},
}
RTL = {
    'src/flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
    'src/flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
    'src/flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def relative(name):
    path = PurePosixPath(name)
    require(name and not path.is_absolute() and '..' not in path.parts and
            '\\' not in name and str(path) == name, 'Invalid path: ' + repr(name))
    return path


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def models(source, group, variant, original, runner):
    if group == 'stopped_core_closure':
        design = (source/'src/flex_core.v').read_text()
        if variant != 'baseline':
            design = runner.change(design, 'end else if (start && !running) begin',
                                   'end else if ((start || resume_execution) && !running) begin')
        instrumented = design.replace('endmodule',
            (source/'experiments/formal_followup/core_closure.vh').read_text()+'\nendmodule')
        return {'design.v': design, 'model.v': instrumented}
    top, loader = original.instrument(source, variant if group == 'ownership_induction' else 'baseline')
    if group == 'loader_gating':
        if variant == 'resume_without_pause':
            loader = runner.change(loader, "if (!paused || loader_error) error_next = 1'b1;",
                                   "if (loader_error) error_next = 1'b1;")
        if variant == 'write_without_staging':
            loader = runner.change(loader, 'if (!paused || loader_error || !staged_valid ||',
                                   'if (!paused || loader_error ||')
        loader = loader.replace('endmodule',
            (source/'experiments/formal_followup/loader_gating.vh').read_text()+'\nendmodule')
    return {'flex_top.v': top, 'flex_loader.v': loader,
            'core_abstract.v': (source/'experiments/formal_ownership/core_abstract.v').read_text()}


def audit_run(run):
    result = read(run/'result.json')
    require(result['schema'] == 'formal-followup-result-v1' and result['status'] == 'passed',
            'Run did not pass: ' + str(run))
    source = run/'source'
    manifest = read(run/'source-manifest.json')
    require(sha(run/'source-manifest.json') == result['source_manifest_sha256'], 'Source manifest differs')
    require(sha(run/'tool.json') == result['tool_sha256'], 'Tool identity differs')
    for name, digest in manifest.items():
        require(sha(source/relative(name)) == digest, 'Source differs: ' + name)
    require(all(manifest.get(name) == digest for name, digest in RTL.items()), 'Baseline RTL differs')
    plan = read(source/'experiments/formal_followup/plan.json')
    require(sha(source/'experiments/formal_followup/plan.json') == result['plan_sha256'] ==
            (source/'experiments/formal_followup/plan.sha256').read_text().split()[0], 'Plan differs')
    require(all(manifest[name] == digest for name, digest in plan['original_inputs_sha256'].items()),
            'Original dependency differs')
    require(set(result['jobs']) == set(EXPECTED), 'Job groups differ')
    original = module(source/'experiments/formal_ownership/run.py', 'saved_ownership')
    runner = module(source/'experiments/formal_followup/run.py', 'saved_followup')
    observed = {}
    for group, expected in EXPECTED.items():
        require(set(result['jobs'][group]) == expected, 'Job inventory differs: ' + group)
        for variant in sorted(expected):
            record = result['jobs'][group][variant]
            job = run/'jobs'/group/variant
            require(read(job/'result.json') == record, 'Job result differs')
            require(record['status'] == 'passed' and record['exit_code'] == 0 and
                    not record['timeout'] and not record['warnings'], 'Job execution failed')
            log = (job/'yosys.log').read_text()
            require('Warning:' not in log and record['expected_marker'] in log, 'Solver outcome differs')
            require(sha(job/'yosys.log') == record['log_sha256'] and
                    sha(job/'run.ys') == record['script_sha256'], 'Solver record differs')
            model = run/'models'/group/variant
            require(set(record['model_sha256']) == {f.name for f in model.iterdir() if f.is_file()},
                    'Model inventory differs')
            for name, digest in record['model_sha256'].items():
                require(sha(model/relative(name)) == digest, 'Model differs: '+name)
            for name, text in models(source, group, variant, original, runner).items():
                require((model/name).read_text() == text, 'Model derivation differs: '+name)
            script = (job/'run.ys').read_text()
            require(script.count('\nsat ') == 1, 'Unexpected solver invocations')
            prefix, command = script.split('\nsat ', 1)
            model_path = Path(prefix.splitlines()[0].split()[-1]).parent
            if group == 'stopped_core_closure':
                wanted = f'read_verilog -formal {model_path}/model.v\nprep -top flex_core -flatten\nchformal -lower\nmemory_map\nopt\ncheck -assert'
                require(command.startswith('-seq 2 -set-init-def -set-def-inputs -prove-asserts -prove-skip 1 '), 'Transition conditions differ')
            else:
                wanted = original.setup_script(model_path).rstrip('\n')
                require(command.startswith('-seq 2 -tempinduct -maxsteps 12 -timeout 100 -set-assumes -prove-asserts '), 'Induction conditions differ')
                require(' -set-at ' not in command and ' -set ' not in command, 'Added directed constraints')
            require(prefix == wanted and command.count('\n') == 1, 'Preparation or command count differs')
            require((' -verify ' if variant == 'baseline' else ' -falsify ') in ' '+command, 'Wrong outcome expectation')
            bases = [int(n) for n in re.findall(r'Base case for induction length (\d+) proven', log)]
            require(bases == record['base_cases_proven'], 'Base-case record differs')
            if variant == 'baseline':
                require(record['counterexample'] is None, 'Baseline has unexpected counterexample')
                if group != 'stopped_core_closure':
                    require(bases == [1, 2], 'Missing checked induction base')
                observed[group+'/'+variant] = {'kind': record['kind'], 'status': 'passed'}
            else:
                regenerated = runner.inspect_cex(job, log, record['kind'], variant)
                require(regenerated is not None and regenerated == record['counterexample'],
                        'Counterexample mechanism differs')
                observed[group+'/'+variant] = {'kind': record['kind'], 'status': 'passed',
                    'mechanism_failure_steps': regenerated['mechanism_failure_steps'],
                    'reachable_base_case': regenerated['reachable_base_case']}
    return observed


def verify(output, summary_path):
    summary = read(summary_path)
    require(summary['schema'] == 'formal-followup-evidence-v1', 'Wrong summary schema')
    evidence = summary['evidence']
    archive = summary_path.parent/relative(evidence['archive_file'])
    require(sha(archive) == evidence['sha256'] and archive.stat().st_size == evidence['bytes'], 'Archive differs')
    require(sha(Path(__file__)) == summary['auditor_sha256'], 'Auditor differs from recorded version')
    with tarfile.open(archive, 'r:gz') as bundle:
        members = bundle.getmembers()
        names = [m.name for m in members]
        require(len(names) == len(set(names)), 'Duplicate archive names')
        for item in members:
            require(item.isfile(), 'Non-file archive member')
            dest = output/relative(item.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(item) as src, dest.open('xb') as dst:
                shutil.copyfileobj(src, dst)
    inventory = read(output/'inventory.json')
    require(sha(output/'inventory.json') == evidence['inventory_sha256'], 'Inventory differs')
    require(set(inventory) | {'inventory.json'} == set(names) and len(inventory) == evidence['files'], 'Member inventory differs')
    for name, expected in inventory.items():
        path = output/relative(name)
        require(path.stat().st_size == expected['bytes'] and sha(path) == expected['sha256'], 'File differs: '+name)
    require(sha(output/'auditor-source.json') == summary['auditor_source_manifest_sha256'], 'Auditor source manifest differs')
    for name, digest in read(output/'auditor-source.json').items():
        require(sha(output/'auditor-source'/relative(name)) == digest, 'Auditor source differs: '+name)
    require(sha(output/'auditor-source/experiments/formal_followup/verify.py') == summary['auditor_sha256'], 'Archived auditor differs')
    observations = {}
    for name in ['final', 'replay']:
        record = summary['runs'][name]
        require(sha(output/name/'result.json') == record['result_sha256'] and
                sha(output/name/'source-manifest.json') == record['source_manifest_sha256'], 'Run identity differs')
        observations[name] = audit_run(output/name)
    require(observations['final'] == observations['replay'], 'Replay observations differ')
    require(read(output/'final/source-manifest.json') == read(output/'replay/source-manifest.json'), 'Replay sources differ')
    require(len(observations['final']) == 8 and summary['checks'] == {
        'unbounded_inductive_proofs': 2, 'universal_transition_proofs': 1,
        'induction_base_case_counterexamples': 4, 'transition_counterexamples': 1}, 'Check count differs')
    require(set(summary['history']) == {'formal-followup-01','formal-followup-02','formal-followup-03'}, 'Diagnostic history differs')
    for name in summary['history']:
        diagnostic = output/'history'/relative(name)
        require((diagnostic/'source-manifest.json').exists(), 'Missing diagnostic source')
        for source_name, digest in read(diagnostic/'source-manifest.json').items():
            require(sha(diagnostic/'source'/relative(source_name)) == digest, 'Diagnostic source differs')
    # The archived checker can recreate normalized WaveJSON; prove it changed no
    # retained observations while auditing them.
    for name, expected in inventory.items():
        require(sha(output/relative(name)) == expected['sha256'], 'Audit changed retained file: '+name)
    return {'schema': 'formal-followup-restoration-v1', 'status': 'passed',
        'archive_sha256': evidence['sha256'], 'files_verified': len(inventory),
        'checks': summary['checks'], 'saved_source_replays_checked': 1,
        'diagnostic_runs_retained': len(summary['history']),
        'solver_executed': False, 'simulator_executed': False,
        'scope': 'Hashes, model derivations and saved proof/counterexample outcomes rechecked; no new solver execution or physical qualification.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', type=Path, default=ROOT/'results/formal_followup.json')
    parser.add_argument('--output', type=Path, help='Fresh directory to retain restored files')
    args = parser.parse_args()
    if args.output:
        out = args.output.resolve()
        out.mkdir(parents=True, exist_ok=False)
        receipt = verify(out, args.summary.resolve())
        (out/'verification.json').write_text(json.dumps(receipt, indent=2, sort_keys=True)+'\n')
    else:
        with tempfile.TemporaryDirectory(prefix='formal-followup-') as directory:
            receipt = verify(Path(directory), args.summary.resolve())
    print(json.dumps(receipt, indent=2, sort_keys=True))

if __name__ == '__main__':
    main()
