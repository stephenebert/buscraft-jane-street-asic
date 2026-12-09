#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Launch the prepared local physical flow, or collect an already launched run.

The immutable preparation is not changed. Interrupted monitoring leaves the
container running; use --collect to resume. Never overwrites a completed run.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import time


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save_new(path, data):
    with Path(path).open('x') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')


def now():
    return datetime.now(timezone.utc).isoformat()


def validate_inputs(prepared):
    for item in prepared['input_files']:
        for key in ('original', 'snapshot'):
            require(sha(item[key]) == item['sha256'], 'prepared input changed: ' + item[key])


def validate_container(info, expected, container, image):
    """Bind collection to the actual prepared command and host asset tree."""
    def option(name):
        require(expected.count(name) == 1, 'missing or duplicate prepared option: ' + name)
        return expected[expected.index(name) + 1]

    require(info['Id'] == container and info['Image'] == image,
            'unexpected container or image')
    require(info['HostConfig']['NetworkMode'] == 'none', 'container network differs')
    require(info['Path'] == 'python3' and info['Args'] == expected[expected.index(image) + 1:],
            'executed flow arguments differ')
    require(info['Config']['WorkingDir'] == option('--workdir'), 'container working directory differs')
    require(info['Name'] == '/' + option('--name'), 'container name differs')
    wanted = {}
    for index, token in enumerate(expected):
        if token != '--mount':
            continue
        fields = {}
        for part in expected[index + 1].split(','):
            key, separator, value = part.partition('=')
            require(key not in fields, 'duplicate mount field: ' + key)
            fields[key] = value if separator else True
        require(set(fields) <= {'type', 'source', 'target', 'readonly'}
                and fields.get('type') == 'bind' and fields.get('source') and fields.get('target')
                and fields.get('readonly', True) is True, 'unsupported prepared mount')
        target = fields['target']
        require(target not in wanted, 'duplicate prepared mount destination: ' + target)
        wanted[target] = dict(Type='bind', Source=fields['source'],
                              Destination=target, RW='readonly' not in fields)
    require(wanted, 'prepared command has no bound input/output mounts')
    actual = {}
    for mount in info['Mounts']:
        target = mount['Destination']
        require(target not in actual and type(mount['RW']) is bool,
                'duplicate or malformed actual mount: ' + target)
        actual[target] = {key: mount[key] for key in ('Type', 'Source', 'Destination', 'RW')}
    require(actual == wanted, 'container bind mounts differ from prepared sources or permissions')
    return dict(name=info['Name'], working_directory=info['Config']['WorkingDir'],
                mounts=[actual[key] for key in sorted(actual)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--physical-root', type=Path, required=True)
    parser.add_argument('--collect', action='store_true')
    args = parser.parse_args()
    root = args.physical_root.resolve()
    require(not (root / 'completion.json').exists(), 'completed run already recorded; preserve it')
    prepared = read(root / 'preparation.json')
    preflight = read(root / 'preflight.json')
    require(prepared.get('schema') == 'pin-routing-physical-preparation-v1'
            and prepared.get('status') == 'prepared_and_preflight_passed'
            and preflight.get('status') == 'passed' and not preflight.get('errors')
            and preflight.get('resolved_config_changes') == {}, 'preparation did not pass')
    validate_inputs(prepared)
    expected = prepared['flow_command'].copy()
    require(len(expected) > 4 and expected[:2] == ['docker', '--host']
            and expected[2].startswith('unix://') and expected[3] == 'run',
            'physical flow requires a local Docker socket')
    require(expected[expected.index('--network') + 1] == 'none', 'physical flow must be offline')
    docker = expected[:3]
    expected.insert(4, '--detach')
    if args.collect:
        process = read(root / 'process.json')
        require(process.get('command') == expected and process.get('launch_returncode') == 0,
                'recorded launch differs from prepared command')
    else:
        require(not (root / 'process.json').exists() and not (root / 'runs').exists(),
                'flow already started; preserve it and use --collect')
        source_commit = subprocess.check_output(
            ['git', '-C', str(Path(__file__).resolve().parents[2]), 'rev-parse', 'HEAD'], text=True).strip()
        started_at = now()
        result = subprocess.run(expected, text=True, capture_output=True)
        process = dict(started_at=started_at, command=expected, launch_returncode=result.returncode,
                       stdout=result.stdout, stderr=result.stderr,
                       source_commit=source_commit,
                       validated_input_records=len(prepared['input_files']))
        save_new(root / 'process.json', process)
        require(result.returncode == 0, 'launch failed: ' + result.stderr)
    container = process['stdout'].strip()
    require(len(container) == 64 and all(char in '0123456789abcdef' for char in container),
            'invalid container identity')
    previous = None
    while True:
        info = json.loads(subprocess.check_output(docker + ['inspect', container], text=True))[0]
        binding = validate_container(info, expected, container, prepared['image'])
        run = root / 'runs/candidate'
        phases = sorted(path.name for path in run.iterdir()
                        if path.is_dir() and path.name[:2].isdigit()) if run.exists() else []
        phase = phases[-1] if phases else 'startup'
        if phase != previous:
            print(now(), phase, flush=True)
            previous = phase
        state = info['State']
        if not state['Running']:
            passed = (state['Status'] == 'exited' and state['ExitCode'] == 0
                      and not state['OOMKilled'] and not state['Error'])
            result = subprocess.run(docker + ['logs', container], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT)
            require(result.returncode == 0, 'could not collect container log')
            log = root / 'flow.log'
            if log.exists():
                require(log.read_bytes() == result.stdout, 'saved flow log differs from container')
            else:
                with log.open('xb') as stream:
                    stream.write(result.stdout)
            record = dict(status='passed' if passed else 'failed', exit_code=state['ExitCode'],
                          container_id=container, image=info['Image'], state=state,
                          finished_at=now(), command=process['command'],
                          process_sha256=sha(root / 'process.json'),
                          flow_log_sha256=sha(root / 'flow.log'), collector_sha256=sha(__file__),
                          container_binding=binding)
            save_new(root / 'completion.json', record)
            print(record['status'].upper(), root / 'completion.json', flush=True)
            return 0 if passed else 1
        time.sleep(20)


if __name__ == '__main__':
    raise SystemExit(main())
