#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reuse pinned local VM, offline, and execute captured portable host sources."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
IMAGE = 'sha256:98961383f16613376b697650e444095510b8b00dfe95179e8ab6a314991ebe8b'
sys.path.insert(0, str(ROOT))
from tools.reproduction_inputs import executable
RUNTIME_SHA = '289fea435e23c025598b4983ea19d2962a0cdab916d853b8ddeb1cf0c03dd9d8'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--runtime', type=Path, required=True, help='Pinned Linux MicroPython binary; checked against RUNTIME_SHA')
    p.add_argument('--docker', default='docker')
    args = p.parse_args()
    args.docker = str(executable(args.docker))
    if not args.runtime.is_file():
        p.error('--runtime must point to the pinned Linux MicroPython binary')
    output = args.output.resolve(); output.mkdir(parents=True, exist_ok=False)
    source = output / 'source'; source.mkdir()
    report = dict(schema='identity-micropython-v1', status='running', heap_bytes=131072,
                  runtime_image=IMAGE, runtime=str(args.runtime), runtime_sha256=sha(args.runtime), commands=[],
                  scope='Actual Unix MicroPython with bounded protocol double; no RTL/SDK/board-memory or latency claim.')
    names = ('demo/asic-bringup/flex_host.py', 'demo/asic-bringup/routing_host.py',
             'demo/asic-bringup/hardware_identity.py', 'demo/asic-bringup/diagnostic_host.py', 'experiments/identity_micropython/client.py',
             'experiments/identity_micropython/run.py', 'experiments/identity_micropython/PLAN.md',
             'tools/reproduction_inputs.py')
    report['source_sha256'] = {name: sha(ROOT / name) for name in names}
    def run(command, label, cwd=None):
        command = list(map(str, command)); report['commands'].append(command)
        result = subprocess.run(command, cwd=cwd, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
        (output / (label + '.log')).write_text(result.stdout)
        if result.returncode:
            raise RuntimeError(label + ' exited ' + str(result.returncode))
        return result.stdout
    try:
        if report['runtime_sha256'] != RUNTIME_SHA:
            raise ValueError('cached VM binary differs from historical qualified identity')
        run([args.docker, 'image', 'inspect', IMAGE, '--format', '{{.Id}}'], 'image-identity')
        for name in names:
            dest = source / name; dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        docker = [args.docker, 'run', '--rm', '--network', 'none', '--read-only',
                  '--mount', 'type=bind,src=' + str(source) + ',dst=/case,readonly',
                  '--mount', 'type=bind,src=' + str(args.runtime.resolve()) + ',dst=/micropython,readonly',
                  '--workdir', '/case', IMAGE, '/micropython', '-X', 'heapsize=128K']
        run(docker + ['-c', 'import sys; print(sys.version); print(sys.implementation)'], 'vm-version')
        client = 'experiments/identity_micropython/client.py'
        report['micropython'] = json.loads(run(docker + [client], 'micropython').strip())
        report['cpython'] = json.loads(run([sys.executable, client], 'cpython', source).strip())
        for key in ('status', 'cases', 'frames', 'commands', 'starts'):
            if report['micropython'][key] != report['cpython'][key]:
                raise ValueError('runtime workload differs: ' + key)
        if any(sha(ROOT / name) != digest for name, digest in report['source_sha256'].items()):
            raise ValueError('source changed during run')
        report['log_sha256'] = {p.name: sha(p) for p in output.glob('*.log')}
        report['status'] = 'passed'
    except BaseException as error:
        report['status'] = 'failed'; report['error'] = repr(error)
        raise
    finally:
        (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
