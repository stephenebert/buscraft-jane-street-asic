#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Collect an existing official precheck after its reporting wrapper was lost.

This never launches checks or edits the original report. A captured container
exit, complete raw XML and every original input binding are required. The
optional package path revalidates this proof instead of trusting a status label.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.hardware_physical import precheck

require, sha = precheck.require, precheck.sha
PROOF_NAMES = (
    'monitor-precheck03.py', 'precheck03-monitor-start.json',
    'precheck03-container-identity.json', 'precheck03-container-completion.json',
    'precheck03-container.log', 'precheck03-report-at-attachment.json',
    'precheck03-wrapper-log-at-attachment.log',
)


def read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'duplicate JSON key: ' + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(), object_pairs_hook=unique)


def child(root, name):
    value = (root / name).resolve()
    require(value.is_relative_to(root.resolve()), 'proof path escapes its directory')
    return value


def bound(path, digest):
    require(Path(path).is_file() and sha(path) == digest, 'changed or missing evidence: ' + str(path))


def timestamp(value):
    # Docker uses RFC3339Nano; Python 3.9's ISO parser rejects nine-digit fractions.
    match = re.fullmatch(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})', value)
    require(match is not None, 'malformed timestamp or missing timezone')
    whole, fraction, zone = match.groups()
    result = datetime.fromisoformat(whole + zone.replace('Z', '+00:00'))
    return result.timestamp() + (int(fraction) / 10 ** len(fraction) if fraction else 0)


def exit_proof(start, completion, identity):
    require(start.get('schema') == completion.get('schema') == 'buscraft-existing-container-monitor-v1',
            'unknown existing-container monitor schema')
    cid = identity.get('id')
    require(isinstance(cid, str) and len(cid) == 64 and
            start.get('container_id') == completion.get('container_id') == cid,
            'container identity changed')
    for name in ('docker_wait_returncode', 'docker_logs_returncode', 'container_exit_code'):
        require(type(completion.get(name)) is int and completion[name] == 0,
                'missing or nonzero exit proof: ' + name)
    require(completion.get('docker_wait_stdout', '').strip() == '0' and
            completion.get('docker_wait_stderr') == '', 'raw Docker wait did not report clean exit zero')
    require(type(start.get('pid')) is int and start['pid'] > 0 and
            completion.get('pid') == start['pid'], 'monitor process identity differs')
    require(completion.get('started_at_utc') == start.get('started_at_utc'),
            'monitor start receipt differs')
    began, ended = timestamp(start['started_at_utc']), timestamp(completion['finished_at_utc'])
    require(ended >= began >= timestamp(identity['state']['StartedAt']), 'invalid execution chronology')
    return ended


def container_binding(identity, record, output, original):
    require(identity.get('image') == record.get('image') == precheck.IMAGE,
            'container used a different official image')
    require(identity.get('path') == 'bash' and identity.get('args') == ['/output/run-in-container.sh', 'precheck'],
            'container command differs')
    require(identity.get('network') == record.get('network') == 'none' and
            identity.get('workdir') == '/output', 'container network or workdir differs')
    mounts = identity.get('mounts', [])
    require(len(mounts) == 2 and len({m['Destination'] for m in mounts}) == 2,
            'unexpected or duplicate container mounts')
    mounts = {m['Destination']: m for m in mounts}
    for destination, source, writable in (('/output', str(output), True), ('/work', record['assets'], False)):
        item = mounts.get(destination, {})
        require(item.get('Type') == 'bind' and item.get('Source') == source and item.get('RW') is writable,
                'container mount differs: ' + destination)
    state = identity.get('state', {})
    require(state.get('Running') is True and state.get('OOMKilled') is False and not state.get('Error'),
            'container was not observed running cleanly')
    require(abs(timestamp(state['StartedAt']) - original['started_unix']) < 5,
            'container start is not bound to original report')
    expected = ['docker', '--host', 'unix:///var/run/docker.sock',
        'run', '--rm', '--pull', 'never', '--network', 'none',
        '--mount', 'type=bind,source=' + record['assets'] + ',target=/work,readonly',
        '--mount', 'type=bind,source=' + str(output) + ',target=/output',
        '--workdir', '/output', '--entrypoint', 'bash', precheck.IMAGE,
        '/output/run-in-container.sh', 'precheck']
    require(record['command'] == original['command'] == expected,
            'original execution command differs from observed container')


def official_cases(path):
    tree = ET.parse(path)
    cases = tree.findall('.//testcase')
    require([item.get('name') for item in cases] == precheck.CHECKS,
            'missing or unexpected official checks')
    require(not tree.findall('.//error') and not tree.findall('.//failure') and not tree.findall('.//skipped'),
            'official precheck contains failure, error or skip')
    return [{'name': item.get('name'), 'seconds': item.get('time')} for item in cases]


def collect(output, monitor):
    output, monitor = Path(output).resolve(), Path(monitor).resolve()
    require(output != monitor and not monitor.is_relative_to(output),
            'recovery proof must be separate from original execution outputs')
    record, original = read(output / 'preparation.json'), read(output / 'report.json')
    require(record.get('schema') == 'buscraft-hardware-official-precheck-preparation-v1' and
            record.get('baseline_commit') == precheck.BASELINE and record.get('clock_mhz') == 40,
            'unexpected prepared candidate')
    require(record.get('expected_checks') == precheck.CHECKS, 'original check inventory differs')
    require(original.get('schema') == 'buscraft-hardware-official-precheck-result-v1' and
            original.get('status') == 'running' and 'returncode' not in original,
            'recovery requires the preserved incomplete reporting state')
    proof = {name: sha(monitor / name) for name in PROOF_NAMES}
    identity, start, completion = [read(monitor / name) for name in
        ('precheck03-container-identity.json', 'precheck03-monitor-start.json', 'precheck03-container-completion.json')]
    original_digest = proof['precheck03-report-at-attachment.json']
    bound(output / 'report.json', original_digest)
    require(identity.get('precheck03-report-at-attachment.json_sha256') == original_digest,
            'original report reference differs from container attachment')
    partial_digest = proof['precheck03-wrapper-log-at-attachment.log']
    bound(output / 'precheck.log', partial_digest)
    require(identity.get('precheck03-wrapper-log-at-attachment.log_sha256') == partial_digest,
            'partial wrapper log reference differs')
    require(completion.get('log_sha256') == proof['precheck03-container.log'], 'container log changed')
    ended = exit_proof(start, completion, identity)
    container_binding(identity, record, output, original)
    cases = official_cases(output / 'tools/precheck/reports/results.xml')
    bound(output / 'preparation.json', original['preparation_sha256'])
    bound(output / 'runner.py', record['runner_sha256'])
    bound(Path(precheck.__file__), record['runner_sha256'])
    for name, digest in record['official_tool_sha256'].items():
        bound(child(output / 'tools', name), digest)
    for name, digest in record['execution_input_sha256'].items():
        bound(child(output, name), digest)
    physical = Path(record['physical_run'])
    require(physical.is_absolute(), 'physical source path is not absolute')
    for name, key in (('preparation.json', 'physical_preparation_sha256'),
                      ('preflight.json', 'preflight_sha256'),
                      ('preflight-resolved.json', 'preflight_resolved_sha256'),
                      ('input/config.json', 'config_sha256')):
        bound(physical / name, record[key])
    if record.get('physical_optimization_sha256') is not None:
        bound(physical / 'input/optimization.json', record['physical_optimization_sha256'])
    physical_completion = read(physical / 'completion.json')
    state = physical_completion.get('state', {})
    require(physical_completion.get('status') == 'passed' and
            type(physical_completion.get('exit_code')) is int and physical_completion['exit_code'] == 0 and
            physical_completion.get('image') == record['physical_image'] and physical_completion.get('container_id') and
            state.get('Status') == 'exited' and state.get('Running') is False and
            type(state.get('ExitCode')) is int and state['ExitCode'] == 0 and state.get('OOMKilled') is False and
            not state.get('Error'), 'physical source flow did not complete cleanly')
    require(read(physical / 'runs/candidate/resolved.json') == read(physical / 'preflight-resolved.json'),
            'physical execution configuration differs')
    expected_layout = {str(physical / 'runs/candidate/final' / kind / (precheck.TOP + '.' + kind))
                       for kind in ('gds', 'lef')}
    require(set(original['input_sha256']) == expected_layout, 'precheck did not use final layout exports')
    for name, digest in original['input_sha256'].items():
        bound(name, digest)
        bound(output / 'input' / Path(name).name, digest)
    expected_evidence = {str(physical / name) for name in ('completion.json', 'preflight.json',
        'preflight-resolved.json', 'runs/candidate/resolved.json', 'runs/candidate/final/metrics.json')}
    require(set(original['physical_evidence']) == expected_evidence, 'physical receipt inventory differs')
    for name, item in original['physical_evidence'].items():
        bound(name, item['sha256'])
        expected_snapshot = output / 'physical-evidence' / Path(name).name
        require(Path(item['snapshot']) == expected_snapshot, 'physical snapshot path differs')
        bound(expected_snapshot, item['sha256'])
    bound(output / 'input/info.yaml', record['metadata_sha256'])
    for name, digest in record['rtl_sha256'].items():
        bound(child(physical / 'input', name), digest)
        bound(child(output / 'input/src', name), digest)
    require(record['rtl_sha256'] == {Path(name).name: digest for name, digest in precheck.RTL.items()},
            'candidate RTL identity differs')
    environment = read(output / 'environment.json')
    require(environment.get('status') == 'ready', 'native environment was not verified')
    result = dict(original)
    result.update(status='passed', returncode=0, finished_unix=ended,
        returncode_basis='Captured exit status of the original Docker container; interrupted wrapper exit is unavailable.',
        checks=cases, environment=environment,
        artifacts={str(path.relative_to(output)): sha(path) for path in sorted(output.rglob('*'))
                   if path.is_file() and path.name != 'report.json'},
        recovery=dict(schema='buscraft-precheck-report-recovery-v1',
            original_report={'path': str(output / 'report.json'), 'sha256': original_digest},
            collector={'path': str(Path(__file__).resolve()), 'sha256': sha(__file__)},
            monitor_directory=str(monitor), proof_files=proof, container_id=identity['id'],
            original_wrapper_exit_available=False))
    return result


def verify_recovered(output, report_path):
    report = read(report_path)
    recovery = report.get('recovery', {})
    require(recovery.get('schema') == 'buscraft-precheck-report-recovery-v1', 'unknown recovered report schema')
    require(recovery.get('collector') == {'path': str(Path(__file__).resolve()), 'sha256': sha(__file__)},
            'recovery collector identity differs')
    expected = collect(output, recovery['monitor_directory'])
    require(report == expected, 'recovered report differs from independently checked execution proof')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--precheck-root', type=Path, required=True)
    parser.add_argument('--monitor-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.resolve().is_relative_to(args.precheck_root.resolve()),
            'recovered report must remain outside original execution evidence')
    require(not args.output.exists(), 'preserve existing recovery report')
    result = collect(args.precheck_root, args.monitor_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
        stream.write('\n')
    print(json.dumps({'status': result['status'], 'checks': len(result['checks']), 'output': str(args.output)}))


if __name__ == '__main__':
    main()
