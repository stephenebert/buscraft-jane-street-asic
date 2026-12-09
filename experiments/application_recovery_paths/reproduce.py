#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run bounded recovery boots using a previously qualified local Linux build."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.application_recovery_paths.run import sha, sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dependency-build', type=Path, required=True,
                        help='Completed qualified Linux dependency directory with completion.json')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--docker-endpoint', default='unix://' + str(Path.home() / '.docker/run/docker.sock'))
    args = parser.parse_args()
    dependency = args.dependency_build.resolve()
    out = args.output.resolve()
    if out.exists() or (ROOT / 'build').resolve() not in out.parents:
        raise ValueError('output must be a new directory inside this checkout build/')
    endpoint = args.docker_endpoint
    if not endpoint.startswith('unix:///') or not Path(endpoint[7:]).is_socket():
        raise ValueError('a local Unix Docker socket is required')
    out.mkdir(parents=True)
    completion = json.loads((dependency / 'completion.json').read_text())
    image, volume = completion['linux_image'], completion['kernel_volume']
    artifacts = dependency / 'linux-build/linux-integration-01'
    docker = ['docker', '--host', endpoint]
    commands = []
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    for name in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'):
        env.pop(name, None)
    initial_sources = sources()
    declaration = {'schema': 'application-recovery-execution-v1',
        'started_utc': datetime.now(timezone.utc).isoformat(), 'runtime': image,
        'kernel_volume': volume, 'dependency_build': str(dependency),
        'completion_sha256': sha(dependency / 'completion.json'),
        'source_manifest': initial_sources, 'network': 'none', 'cpus': 2, 'memory': '3g'}
    (out / 'declaration.json').write_text(json.dumps(declaration, indent=2) + '\n')

    def run(name, command):
        with (out / (name + '.log')).open('w') as stream:
            result = subprocess.run([str(c) for c in command], cwd=ROOT, env=env,
                                    stdout=stream, stderr=subprocess.STDOUT)
        commands.append({'name': name, 'command': [str(c) for c in command], 'exit_code': result.returncode})
        (out / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(name + ' failed; see ' + str(out / (name + '.log')))
        print(name + ': passed', flush=True)

    def container(source, target, arguments):
        return docker + ['run', '--rm', '--name', 'buscraft-recovery-' + uuid.uuid4().hex[:10],
            '--network', 'none', '--platform', 'linux/arm64', '--cpus', '2', '--memory', '3g',
            '--workdir', '/work', '--mount', 'type=bind,source=' + str(source) + ',target=/work,readonly',
            '--mount', 'type=bind,source=' + str(target) + ',target=/out',
            '--mount', 'type=bind,source=' + str(artifacts) + ',target=/artifacts,readonly',
            '--mount', 'type=bind,source=' + str(dependency) + ',target=/dependency-release,readonly',
            '--mount', 'type=volume,source=' + volume + ',target=/kernel-work,readonly',
            '--env', 'PYTHONPATH=/work', '--env', 'PYTHONDONTWRITEBYTECODE=1',
            '--env', 'STALLED_RUNTIME_ID=' + image, '--entrypoint', 'python3', image, '-B'] + arguments

    try:
        run('runtime-inspect', docker + ['image', 'inspect', image, '--format', '{{.Id}} {{.Os}} {{.Architecture}}'])
        if (out / 'runtime-inspect.log').read_text().strip() != image + ' linux arm64':
            raise ValueError('runtime identity differs')
        checker = ['/work/tools/check_race_window_dependencies.py', '--dependency-binding',
            '/dependency-release/completion.json', '--artifacts', '/artifacts', '--runtime-image', image,
            '--kernel-build', '/kernel-work/build']
        run('dependency-before', container(ROOT, out, checker + ['--output', '/out/dependency-before.json']))
        fixture = out / 'fixture'
        fixture.mkdir()
        run('fixture-build', container(ROOT, fixture, ['/work/experiments/stalled_host_linux/build_fixture.py']))
        run('prepare', [sys.executable, '-I', '-B', ROOT / 'experiments/application_recovery_paths/run.py',
            'prepare', '--output', out / 'run', '--artifacts', artifacts, '--fixture', fixture / 'kernel_fixture.ko',
            '--phase', 'measured', '--runtime-image', image])
        run('linux-and-uart', container(out / 'run/source', out / 'run',
            ['-m', 'experiments.application_recovery_paths.run', 'run', '--output', '/out',
             '--artifacts', '/artifacts', '--timeout', '600']))
        run('independent-audit', [sys.executable, '-B', '-m', 'experiments.application_recovery_paths.verify',
            out / 'run', '--output', out / 'audit.json', '--kernel-image', artifacts / 'kernel-artifacts/Image'])
        run('dependency-after', container(ROOT, out, checker + ['--output', '/out/dependency-after.json']))
        if sources() != initial_sources:
            raise ValueError('source changed during execution')
        declaration['status'] = 'passed'
    except Exception as error:
        declaration['status'] = 'failed'
        declaration['error'] = repr(error)
        raise
    finally:
        declaration['finished_utc'] = datetime.now(timezone.utc).isoformat()
        (out / 'completion.json').write_text(json.dumps(declaration, indent=2) + '\n')


if __name__ == '__main__':
    main()
