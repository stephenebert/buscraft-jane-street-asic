#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Re-audit retained routed OCaml client executions from portable raw evidence.

No compiler, simulator, Docker daemon or external build directory is needed.
The original receipts retain their source revision; exact snapshots bind the
executed client/checker bytes to the release being inspected.
"""
import argparse
import json
from pathlib import Path
import sys
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_flex_migration_evidence import contained, verify_manifest
from tools.check_flex_submission import read, require, sha
from tools.retained_source_versions import CURRENT, RETAINED, compare

BASE = 'results/pin_routing_ocaml'
MANIFEST_SHA = 'cc745a8cfd8cfcd8d9006e5d25b2a8a998a786b860b4312c343348836116380f'
RECIPE = dict(address=32, pointer=14, data_byte=1, fall_in_byte=3)
ROUTES = {0: [6, 1, 4, 3], 1: [2, 5, 0, 7]}
IMAGE = 'sha256:b6d35cb2d708010c943a3fcf7564ea7bb175d2f14defa74fe4f217033572c7e0'


def checked(root, name, expected=None):
    path = contained(root, name)
    require(expected is None or sha(path) == expected, 'Retained OCaml file changed: ' + name)
    return path


def extract(path, output):
    """Only regular files; validate the whole archive before creating members."""
    with tarfile.open(path, 'r:gz') as archive:
        members = archive.getmembers()
        names = [item.name for item in members]
        require(len(names) == len(set(names)), 'Duplicate OCaml archive member')
        for member in members:
            name = Path(member.name)
            require(member.isfile() and not name.is_absolute() and '..' not in name.parts,
                    'Unsafe OCaml archive member')
        for member in members:
            target = output / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())


def check_sources(directory, root, expected):
    manifest = read(checked(directory, 'source-manifest.json'))
    require(manifest and set(manifest) <= set(expected), 'Unexpected OCaml checker source inventory')
    for name, digest in manifest.items():
        require(expected[name] == digest, 'OCaml checker differs from execution receipt: ' + name)
        compare(root, name, digest, sha(checked(root, name)))
        checked(directory, 'source-root/' + name, digest)
    return manifest


def check_commands(directory, receipt, engine):
    commands = read(checked(directory, 'commands.json', receipt['commands_sha256']))
    labels = ('compile-interface', 'compile-client', 'compile-example', 'repaired',
              'old-short-read', 'invalid-address', 'existing-output')
    require(len(commands) == 7 and [r['log'] for r in commands] == [n+'.log' for n in labels],
            'OCaml subprocess inventory differs')
    require([r['exit_code'] for r in commands] == [0,0,0,0,1,2,2], 'OCaml subprocess exit differs')
    base = commands[3]['argv']
    require(len(base) == 17 and base[1] == '--root' and base[3] == '--python'
            and base[5:13] == ['--hardware-profile','flex-v3','--engine',str(engine),
                                '--pin-mapping',','.join(map(str, ROUTES[engine])), '--writable-mask','4']
            and base[13:16] == ['--runtime-image','b6d35cb2d708','--output'],
            'OCaml successful invocation routing differs')
    original_root = base[2]
    original_output = str(Path(base[16]).parent)
    require(base[0] == original_output+'/client/qualify-trigger' and base[16] == original_output+'/repaired',
            'OCaml executable/output binding differs')
    client = original_output + '/client'
    compiler = receipt['compiler']['path']
    expected_compile = [[compiler,'-w','+a','-c','trigger.mli'],
                        [compiler,'-w','+a','-c','trigger.ml'],
                        [compiler,'-w','+a','unix.cma','trigger.cmo','example.ml','-o','qualify-trigger']]
    require([r['argv'] for r in commands[:3]] == expected_compile
            and all(r['cwd'] == client for r in commands[:3]), 'OCaml compiler commands differ')
    wanted = [base,
              base[:-1] + [original_output+'/old-short-read','--candidate',original_output+'/old-short-read.hex'],
              base[:-1] + [original_output+'/invalid-address','--address','128'],
              base]
    require([r['argv'] for r in commands[3:]] == wanted and
            all(r['cwd'] == original_root for r in commands[3:]), 'OCaml control commands differ')
    for name in labels:
        checked(directory, name+'.log')
    require((directory/'invalid-address.log').read_text() == 'OCaml: address must be 8..119\n'
            and not (directory/'invalid-address').exists(), 'Invalid recipe reached the checker')
    require((directory/'existing-output.log').read_text() ==
            "INVALID: [Errno 17] File exists: '"+original_output+"/repaired'\nOCaml: invalid check: checker exited 2\n",
            'Existing-output control did not preserve prior evidence')
    return original_output


def check_case(directory, root, original_output, engine, name, receipt, expected_sources):
    run = directory/name
    sources = check_sources(run, root, expected_sources)
    runtime = read(checked(run, 'runtime.json'))
    require(runtime == receipt['runtime'] and runtime['image_id'] == IMAGE and
            runtime['architecture'] == 'arm64' and runtime['network_during_simulation'] == 'none' and
            runtime['fresh_runtime'] is False and runtime['rebuilt'] is False and
            runtime['manifest_sha256'] == sources['demo/reviewer/runtime-manifest.json'],
            'OCaml runtime identity/scope differs')
    require(runtime['docker_endpoint'].startswith('unix://'), 'OCaml run used remote Docker')
    expected_status, expected_exit, passed, words = ('qualified',0,120,64) if name == 'repaired' else ('rejected',1,96,61)
    packet = run/'run/result'
    # Run the unchanged observer against its captured source tree. Importing the
    # live observer would incorrectly require old helper bytes in today's tree.
    # Every captured source and archive member was hash-checked above.
    worker = ('import json,sys;sys.path.insert(0,sys.argv[1]);'
              'from pathlib import Path;from experiments.recipe_preflight.audit import audit;'
              'print(json.dumps(audit(Path(sys.argv[2]),json.loads(sys.argv[3]),'
              '"flex-v3",int(sys.argv[4]),json.loads(sys.argv[5]),4)))')
    completed = subprocess.run([sys.executable, '-B', '-I', '-c', worker,
        str(run / 'source-root'), str(packet), json.dumps(RECIPE), str(engine), json.dumps(ROUTES[engine])],
        check=True, capture_output=True, text=True)
    fresh = json.loads(completed.stdout)
    retained = read(checked(packet, 'report.json', receipt['report_sha256']))
    require(fresh == retained, 'Retained OCaml verdict differs from independent raw audit')
    require(fresh['status'] == receipt['status'] == expected_status and
            fresh['passed_cases'] == receipt['passed'] == passed and
            fresh['cases_total'] == receipt['total'] == 120 and
            fresh['program_words'] == receipt['program_words'] == words,
            'OCaml repaired/original outcomes differ')
    require(read(checked(run, 'console.log')) == fresh, 'Checker subprocess output differs from report')
    checked(packet, 'candidate.hex', receipt['candidate_sha256'])
    if name == 'repaired':
        require((packet/'qualified.hex').read_bytes() == (packet/'candidate.hex').read_bytes(),
                'Qualified OCaml image differs')
    else:
        require(not (packet/'qualified.hex').exists(), 'Rejected OCaml firmware was exported')
        require((packet/'candidate-input.hex').read_bytes() == checked(directory, 'old-short-read.hex').read_bytes(),
                'Rejected candidate is not the preserved client input')
    selected_ids = ('lifetime-full_target-h5000000-p0', 'lifetime-short_unrelated_stop-h5000000-p0')
    cases = {case['id']:case for case in fresh['cases']}
    require(receipt['selected_cases'] == [cases[name] for name in selected_ids], 'OCaml selected traces differ')
    require(read(checked(run, 'inputs/requested-recipe.json')) == RECIPE, 'OCaml requested recipe changed')
    completion = read(checked(run, 'completion.json'))
    expected = dict(hardware_profile='flex-v3',engine=engine,pin_mapping=ROUTES[engine],writable_mask=4,
        status=expected_status,exit_code=expected_exit,report_sha256=receipt['report_sha256'],
        source_unchanged=True,requested_recipe=RECIPE,
        requested_candidate_sha256=None if name == 'repaired' else sha(directory/'old-short-read.hex'),runtime_image=IMAGE)
    require(completion == expected, 'OCaml completion identity/outcome differs')
    command = read(checked(run, 'command.json'))
    runtime_command = [IMAGE,'/usr/local/bin/python3','-B','/work/experiments/recipe_preflight/runner.py',
        '--recipe','/inputs/requested-recipe.json','--output','/results/result',
        '--hardware-profile','flex-v3','--engine',str(engine),'--pin-mapping',','.join(map(str,ROUTES[engine])),
        '--writable-mask','4']
    if name == 'old-short-read':
        runtime_command += ['--candidate','/inputs/requested-candidate.hex']
        require(checked(run,'inputs/requested-candidate.hex').read_bytes() == (directory/'old-short-read.hex').read_bytes(),
                'Docker candidate differs from OCaml input')
    require(IMAGE in command and command[command.index(IMAGE):] == runtime_command,
            'Recorded Docker checker invocation differs')
    # The host receipt is an argv list, not proof inferred from a status string.
    prefix = ['docker','--host',runtime['docker_endpoint'],'run','--name',command[5],
        '--rm','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges',
        '--pids-limit','128','--memory','2g','--cpus','2','--tmpfs','/tmp',
        '--mount','type=bind,src='+original_output+'/'+name+'/source-root,dst=/work,readonly',
        '--mount','type=bind,src='+original_output+'/'+name+'/inputs,dst=/inputs,readonly',
        '--mount','type=bind,src='+original_output+'/'+name+'/run,dst=/results']
    require(command == prefix + runtime_command, 'Docker runtime isolation/mounts differ')
    return dict(candidate=name,status=expected_status,passed_cases=passed,failed_cases=120-passed,
                cases_total=120,program_words=words,pin_mapping=ROUTES[engine],writable_mask=4)


def verify(root=ROOT):
    root = Path(root).resolve()
    manifest = read(checked(root, BASE+'/manifest.json', MANIFEST_SHA))
    require(manifest['schema'] == 'pin-routing-ocaml-manifest-v1', 'Unknown OCaml evidence manifest')
    integrity = verify_manifest(root, manifest)
    summary = read(checked(root, BASE+'/receipt.json'))
    require(summary['schema'] == 'pin-routing-ocaml-retained-v1' and summary['status'] == 'passed'
            and summary['hardware_profile'] == 'flex-v3' and summary['recipe'] == RECIPE
            and summary['total_raw_histories'] == 480 and [r['engine'] for r in summary['engines']] == [0,1],
            'Incomplete routed OCaml coverage')
    source_versions = []
    for name, digest in summary['source_sha256'].items():
        current = sha(checked(root, name))
        if current != digest and name not in CURRENT and name not in RETAINED:
            raise ValueError('Retained OCaml file changed: ' + name)
        change = compare(root, name, digest, current)
        if change:
            source_versions.append(change)
    outcomes = []
    with tempfile.TemporaryDirectory(prefix='routing-ocaml-audit-') as work:
        for record in summary['engines']:
            engine = record['engine']
            require(record['pin_mapping'] == ROUTES[engine] and record['writable_mask'] == 4
                    and record['repaired_passed'] == 120 and record['original_passed'] == 96
                    and record['cases_per_candidate'] == 120, 'Retained OCaml route/outcome differs')
            destination = Path(work)/('engine'+str(engine));destination.mkdir()
            extract(checked(root, record['archive']), destination)
            receipt = read(checked(destination, 'receipt.json', record['original_receipt_sha256']))
            require(receipt['schema'] == 'ocaml-trigger-example-v1' and receipt['status'] == 'passed'
                    and receipt['hardware_profile'] == 'flex-v3' and receipt['engine'] == engine
                    and receipt['pin_mapping'] == ROUTES[engine] and receipt['writable_mask'] == 4
                    and receipt['recipe'] == RECIPE and receipt['source_head'] == record['original_source_head']
                    and receipt['commands_sha256'] == record['original_commands_sha256']
                    and receipt['invalid_controls'] == record['invalid_controls'] == dict(address_128=2,existing_output=2),
                    'Original OCaml client receipt differs')
            require(set(receipt['client_source_sha256']) == {'trigger.ml','trigger.mli','example.ml','verify.py'},
                    'Incomplete OCaml client source')
            for name,digest in receipt['client_source_sha256'].items():
                checked(destination, 'client/'+name, digest)
                require(summary['source_sha256']['demo/ocaml-trigger/'+name] == digest, 'Client source binding differs')
            checked(destination, 'client/qualify-trigger', receipt['executable_sha256'])
            original_output = check_commands(destination, receipt, engine)
            require(set(receipt['reports']) == {'repaired','old-short-read'}, 'Incomplete OCaml candidate reports')
            cases = [check_case(destination,root,original_output,engine,name,receipt['reports'][name],summary['source_sha256'])
                     for name in ('repaired','old-short-read')]
            outcomes.append(dict(engine=engine,pin_mapping=ROUTES[engine],writable_mask=4,candidates=cases,
                                 invalid_controls=receipt['invalid_controls']))
    return dict(schema='routing-ocaml-evidence-audit-v1',status='passed',hardware_profile='flex-v3',
                manifest_sha256=MANIFEST_SHA,integrity=integrity,engines=outcomes,raw_histories_reaudited=480,
                source_files_verified=len(summary['source_sha256']),
                historical_execution_is_current=False, source_versions=source_versions,
                scope='Offline raw recipe re-audit and retained subprocess/source binding; no new OCaml compilation, simulator or physical-hardware execution.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(verify(args.root),indent=2,sort_keys=True))
