#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check downloaded candidate Actions receipts against their commit and local traces.

This is an offline audit of retained GitHub logs, not another simulation. It
preserves partial RTL evidence when software or job completion failed. It cannot
recover raw remote traces omitted by the logs-only transport.
"""
import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
FIRST_HEAD = 'c86f8170d1608d1b15e312f8b85687e45f378847'
REPO = 'stephenebert/buscraft'
RUNNER = 'tools/hosted_candidate_smoke.py'
WORKFLOW = '.github/workflows/hosted-smoke.yaml'
MANIFEST = 'tools/hosted_candidate_tests.json'
CANDIDATE = 'experiments/hardware_extension/rtl/flex_core.v'
CORE_SHA = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
RTL_FILES = tuple('src/'+p for p in ('flex_core.v', 'flex_loader.v', 'flex_top.v',
                                   'programmable_output.v', 'project.v'))
STEPS = (
    'Set up job', 'Verify dispatch source and private repository before checkout',
    'Checkout exact candidate source and frozen baseline history', 'Verify checkout',
    'Set up Python', 'Install fresh dependencies without pip cache',
    'Run exact zero-skip profile/controller/host software checks',
    'Run candidate core and public-top byte applications at actual 25 ns',
    'Print exact source/test receipts and fail incomplete checks',
    'Post Checkout exact candidate source and frozen baseline history', 'Complete job')
DERIVED = {
    'core_tb.v': 'c6e6b1efba88e39274688de4270e31580a22e484963f63d18de3ddfeda732fe5',
    'application_tb.v': '82466faf38734736695903cd1a150a4fa68297085b0dfba8ebf9a1e02083e306'}
TIMESTAMP = re.compile(r'^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key: '+key)
        result[key] = value
    return result


def loads(text):
    return json.loads(text, object_pairs_hook=unique)


def blob(head, name):
    require(re.fullmatch('[0-9a-f]{40}', head) is not None, 'invalid source commit')
    require(not Path(name).is_absolute() and '..' not in Path(name).parts, 'unsafe source path')
    return subprocess.check_output(['git', '-C', str(ROOT), 'show', head+':'+name],
                                   stderr=subprocess.PIPE)


def candidate_ref(head):
    """Read the guarded ref from the tested commit, including historical names."""
    try:
        tree = ast.parse(blob(head, RUNNER).decode())
    except (SyntaxError, UnicodeDecodeError) as error:
        raise ValueError('invalid tested runner source') from error
    assignments = [node for node in tree.body if isinstance(node, ast.Assign)
                   and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                   and node.targets[0].id == 'REF']
    stores = [node for node in ast.walk(tree)
              if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == 'REF']
    require(len(assignments) == len(stores) == 1, 'tested runner must have one literal REF assignment')
    value = assignments[0].value
    require(isinstance(value, ast.Constant) and type(value.value) is str,
            'tested runner REF must be a literal string')
    ref = value.value
    require(re.fullmatch(r'refs/heads/(?:[A-Za-z0-9_-]+/)*buscraft-hardware-exploration', ref) is not None,
            'tested runner ref is not the hardware candidate branch')
    workflow = blob(head, WORKFLOW).decode()
    guards = re.findall(r'^[ \t]*test[ \t]+"\$GITHUB_REF"[ \t]+=[ \t]+(refs/heads/[^\s\'";]+)[ \t]*$',
                        workflow, re.MULTILINE)
    references = re.findall(r'\$(?:GITHUB_REF\b|\{GITHUB_REF\})', workflow)
    require(guards == [ref] and len(references) == 1,
            'tested workflow must have one matching literal ref guard')
    return ref


def lines(data):
    return [TIMESTAMP.sub('', line) for line in data.decode('utf-8-sig').splitlines()]


def record(data, marker):
    found = [line[len(marker):] for line in lines(data) if line.startswith(marker)]
    require(len(found) == 1, 'missing or duplicate record: '+marker.strip())
    return loads(found[0])


def final_record(data):
    text = lines(data)
    start = [i for i, s in enumerate(text) if s == 'BUSCRAFT_CANDIDATE_RESULT_BEGIN']
    end = [i for i, s in enumerate(text) if s == 'BUSCRAFT_CANDIDATE_RESULT_END']
    require(len(start) == len(end) == 1 and end[0] == start[0]+2, 'invalid final record framing')
    return loads(text[start[0]+1])


def source_hashes(head, values, required):
    require(type(values) is dict and set(required) <= set(values), 'required source bindings missing')
    for name, digest in values.items():
        require(sha(blob(head, name)) == digest, 'source differs from tested commit: '+name)


def software(value, head):
    plan = loads(blob(head, MANIFEST))
    initial = loads(blob(FIRST_HEAD, MANIFEST))['expected_test_ids']
    expected = plan['expected_test_ids']
    require(len(initial) == 120 and len(expected) == len(set(expected)) and set(initial) <= set(expected),
            'original 120 checks were dropped or identities duplicated')
    require(value['status'] == 'passed' and value['errors'] == [], 'software did not pass')
    require(type(value['tests_run']) is int and value['tests_run'] == len(expected), 'software count differs')
    cases = value['cases']
    require(len(cases) == len(expected) and len({c['id'] for c in cases}) == len(cases)
            and {c['id'] for c in cases} == set(expected), 'software identities differ')
    require(all(c['status'] == 'passed' for c in cases), 'software failure, skip or incomplete result')
    collection = value['collection']
    require(collection['status'] == 'passed' and collection['expected_count'] == collection['actual_count'] == len(expected),
            'collection count or result differs')
    require(all(collection[k] == [] for k in ('missing', 'unexpected', 'duplicates', 'loader_errors', 'source_errors')),
            'collection errors remain')
    runner = '/home/runner/work/buscraft/buscraft'
    require(collection['bound_test_path'] == runner+'/test' and collection['module_sources'] == {
        name: runner+'/'+name.replace('.', '/')+'.py' for name in plan['modules']},
        'collected modules do not resolve to the tested repository')
    require(value['collection_sha256'] == sha((json.dumps(collection, indent=2)+'\n').encode()),
            'collection file hash differs from logged contents')
    required = {CANDIDATE, MANIFEST, WORKFLOW, 'tools/hosted_candidate_smoke.py',
                'test/test_hosted_candidate_smoke.py', 'test/requirements.txt', *RTL_FILES}
    required.update(name.replace('.', '/')+'.py' for name in plan['modules'])
    source_hashes(head, value['source_hashes'], required)
    return dict(tests=len(expected), skips=0, bound_sources=len(value['source_hashes']))


def rtl(value, head, references):
    require(value['status'] == 'passed' and value['candidate_core_sha256'] == CORE_SHA
            and sha(blob(head, CANDIDATE)) == CORE_SHA, 'candidate RTL identity/result differs')
    require(type(value['clock_period_ps']) is int and value['clock_period_ps'] == 25000,
            'wrong RTL clock period')
    require(value['core'] == {'cases': 7428, 'assertions': 23060}
            and all(type(v) is int for v in value['core'].values()), 'core coverage differs')
    require(value['observed_clocks'] == {
        'core': {'period_ps': 25000, 'edges': 105819},
        'application': {'period_ps': 25000, 'edges': 747301}}, 'observed clock coverage differs')
    require(set(value['frozen_rtl_hashes']) == set(RTL_FILES), 'frozen RTL inventory differs')
    for name in RTL_FILES:
        require(sha(blob(BASELINE, name)) == sha(blob(head, name)) == value['frozen_rtl_hashes'][name],
                'frozen RTL changed: '+name)
    derivation = value['derivation']
    require(set(derivation) == {'run.py', 'firmware.py', 'README.md', *DERIVED}, 'fixture inventory differs')
    for name, item in derivation.items():
        original = 'experiments/hardware_extension/'+name
        expected = sha(blob(head, original))
        require(item['original'] == original and item['original_sha256'] == expected,
                'fixture source differs: '+name)
        require(item['derived_sha256'] == DERIVED.get(name, expected), 'fixture derivation differs: '+name)
    require(value['decoded_uart_frames'] == 582, 'UART frame count differs')
    comparisons, kinds = [], set()
    require(len(references) == len(set(references)), 'duplicate local reference packet')
    for directory in references:
        local = loads((directory/'report.json').read_bytes())
        require(local['status'] == 'pass' and local['clock_period_ns'] == 25, 'local reference is not a passing 25 ns packet')
        kinds.add(local['application_kind'])
        require(local['application'] == value['application'], 'local application totals differ')
        cases = loads((directory/'cases.json').read_bytes())
        require([c['id'] for c in cases] == value['application_case_ids'], 'application case identities differ')
        observed = {}
        for name in ('responses.csv', 'uart-bits.txt'):
            digest = sha((directory/name).read_bytes())
            require(digest == local['observation_hashes'][name] == value['observation_hashes'][name],
                    'hosted/local observation differs: '+name)
            observed[name] = digest
        comparisons.append(dict(path=str(directory), report_sha256=sha((directory/'report.json').read_bytes()),
                                matching_observations=observed))
    require(len(comparisons) >= 2 and {'rtl-functional', 'mapped-functional'} <= kinds,
            'require independent retained RTL and routed reference packets')
    return dict(core_cases=7428, core_assertions=23060, application=value['application'],
                clock_period_ps=25000, observed_clocks=value['observed_clocks'], local_comparisons=comparisons)


def audit(directory, expected_sha, references):
    result = dict(schema='buscraft-hosted-candidate-independent-audit-v1', status='failed',
        audited_at_utc=datetime.now(timezone.utc).isoformat(), expected_sha=expected_sha,
        audit_source_sha256=sha(Path(__file__).read_bytes()), checks={}, errors=[], evidence={},
        limits=['Offline review of GitHub metadata and log receipts, with source checked against the exact Git commit.',
                'Remote raw simulator files were not uploaded. Their logged hashes match retained local RTL and routed observations.',
                'The hosted job covers bounded software and functional RTL only; it does not rerun Linux or physical implementation.',
                'No SDF delays, physical board, pad, package or silicon measurements.'])
    def check(name, operation):
        try:
            result['checks'][name] = dict(status='passed', details=operation())
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
            result['checks'][name] = dict(status='failed', error=str(error))
            result['errors'].append(name+': '+str(error))
    run = loads((directory/'run.json').read_bytes())
    jobs = loads((directory/'jobs.json').read_bytes())
    artifacts = loads((directory/'artifacts.json').read_bytes())
    result.update(run_id=run['id'], run_url=run['html_url'], recorded_conclusion=run['conclusion'])
    def run_identity():
        ref = candidate_ref(expected_sha)
        require(run['head_sha'] == expected_sha and 'refs/heads/'+run['head_branch'] == ref
                and run['event'] == 'workflow_dispatch' and run['path'] == WORKFLOW,
                'run source, branch or trigger differs')
        require(run['repository']['full_name'] == REPO and run['repository']['private'] is True,
                'wrong or public repository')
        workflow = blob(expected_sha, WORKFLOW).decode()
        for item in ('on:\n  workflow_dispatch:', 'timeout-minutes: 20', 'contents: read',
                     'persist-credentials: false'):
            require(item in workflow, 'workflow guard missing: '+item)
        for item in ('push:', 'pull_request:', 'schedule:', 'actions/upload-artifact',
                     'actions/cache', 'cache:', 'contents: write'):
            require(item not in workflow, 'unexpected workflow trigger, upload or permission: '+item)
        require(run['status'] == 'completed' and run['conclusion'] == 'success', 'workflow did not finish successfully')
        require(jobs['total_count'] == len(jobs['jobs']) == 1, 'unexpected jobs')
        job = jobs['jobs'][0]
        require(job['run_id'] == run['id'] and job['head_sha'] == expected_sha
                and job['run_attempt'] == run['run_attempt'] and job['status'] == 'completed'
                and job['conclusion'] == 'success' and job['name'] == 'check', 'job identity/result differs')
        steps = {s['name']: s for s in job['steps']}
        require(len(steps) == len(job['steps']) and set(STEPS) <= set(steps), 'required job steps missing or duplicated')
        for name, step in steps.items():
            require(step['status'] == 'completed' and (step['conclusion'] == 'success'
                    or name == 'Post Set up Python' and step['conclusion'] == 'skipped'), 'nonpassing job step: '+name)
        require(artifacts == {'total_count': 0, 'artifacts': []}, 'unexpected artifact uploads')
        return dict(run_id=run['id'], job_id=job['id'], private=True, artifacts=0, ref=ref)
    check('run_identity_and_completion', run_identity)
    with zipfile.ZipFile(directory/'logs.zip') as archive:
        members = archive.namelist()
        require(len(members) == len(set(members)), 'duplicate ZIP members')
        require(all(not Path(n).is_absolute() and '..' not in Path(n).parts for n in members), 'unsafe log ZIP member')
        def step_log(number):
            candidates = [n for n in members if n.startswith('check/'+str(number)+'_') and n.endswith('.txt')]
            require(len(candidates) == 1, 'missing or duplicate individual step log '+str(number))
            name = candidates[0]; data = archive.read(name)
            result['evidence']['logs.zip/'+name] = sha(data)
            return data
        parsed = {}
        def read_software():
            data = step_log(7)
            parsed['software'] = record(data, 'BUSCRAFT_CANDIDATE_SOFTWARE ')
            require(record(data, 'BUSCRAFT_CANDIDATE_COLLECTION ') == parsed['software']['collection'],
                    'collection and software records differ')
            return software(parsed['software'], expected_sha)
        def read_rtl():
            parsed['rtl'] = record(step_log(8), 'BUSCRAFT_CANDIDATE_RTL ')
            return rtl(parsed['rtl'], expected_sha, references)
        check('software', read_software)
        check('rtl', read_rtl)
        def summary():
            value = final_record(step_log(9)); result['recorded_summary_status'] = value['status']
            require(value['status'] == 'passed' and value['errors'] == [], 'hosted summary did not pass')
            require(value['expected_sha'] == value['source_head'] == expected_sha
                    and value['repository'] == REPO and value['ref'] == candidate_ref(expected_sha), 'summary source identity differs')
            require(value['software'] == parsed['software'] and value['rtl'] == parsed['rtl'], 'step and final records differ')
            require(value['source_hashes'] == parsed['software']['source_hashes'], 'summary source hashes differ')
            count = result['checks']['software']['details']['tests']
            require(value['totals'] == dict(software=count, software_skips=0, core_cases=7428, application_cases=45), 'summary totals differ')
            expected_packages = dict(line.split('==') for line in blob(expected_sha, 'test/requirements.txt').decode().splitlines()
                                     if line and not line.startswith('#'))
            require(value['runtime']['packages'] == expected_packages and value['runtime']['python'].startswith('3.11.'), 'runtime versions differ')
            require(any('No full Linux' in s and 'SDF' in s and 'silicon' in s for s in value['limits']), 'qualification limits missing')
            return dict(totals=value['totals'], runtime=value['runtime'])
        check('summary_consistency', summary)
    for name in ('run.json', 'jobs.json', 'artifacts.json', 'logs.zip'):
        result['evidence'][name] = sha((directory/name).read_bytes())
    result['status'] = 'passed' if not result['errors'] else 'failed'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--expected-sha', required=True)
    parser.add_argument('--reference', type=Path, action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    value = audit(args.directory.resolve(), args.expected_sha, [p.resolve() for p in args.reference])
    with args.output.open('x') as stream:
        json.dump(value, stream, indent=2); stream.write('\n')
    print(json.dumps({k: value[k] for k in ('status', 'run_id', 'errors')}))
    return 0 if value['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
