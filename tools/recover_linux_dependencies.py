#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the unchanged 25 Linux qualification phases using verified cached sources.

The prior attempt supplies its newly built runtime, not a passing Linux result.
This produces a separate Linux-only completion; it never replaces that attempt.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
SCOPE = 'Linux dependency qualification only; previous reviewer run retained separately'


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def capture(command, cwd=ROOT):
    return subprocess.check_output(command, cwd=cwd, text=True).strip()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prior-run', type=Path, required=True)
    p.add_argument('--source-cache', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    prior, cache, output = (v.resolve() for v in (a.prior_run, a.source_cache, a.output))
    require(not capture(['git', 'status', '--porcelain', '--untracked-files=all']), 'Commit source changes first')
    require(cache.is_dir(), 'Source cache directory missing')
    require(not output.exists(), 'Recovery output already exists')
    from experiments.release_integration.source_cache import KERNEL_SHA
    require(sha(cache / KERNEL_SHA) == KERNEL_SHA, 'Cached Linux archive differs from pinned source')
    endpoint = capture(['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'])
    require(endpoint.startswith('unix://'), 'Local Unix Docker endpoint required')
    docker = ['docker', '--host', endpoint]
    binding = json.loads((prior / 'runtime-binding.json').read_text())
    old_commands = json.loads((prior / 'commands.json').read_text())
    require(binding['base_fresh_runtime'] is True and binding['linux_build_cache_disabled'] is True,
            'Prior attempt does not record the requested fresh runtime build')
    for name in ('reviewer', 'linux-runtime-build'):
        matching = [c for c in old_commands if c['name'] == name]
        require(len(matching) == 1 and matching[0]['returncode'] == 0, 'Prior runtime phase failed: ' + name)
    require(sha(ROOT / 'demo/reviewer/runtime-manifest.json') == binding['base_manifest_sha256'] and
            sha(ROOT / 'experiments/release_integration/Dockerfile') == binding['extension_dockerfile_sha256'],
            'Runtime recipes differ from prior build')
    image = binding['linux_image']
    info = json.loads(capture(docker + ['image', 'inspect', image]))[0]
    require(info['Id'] == image and info['Architecture'] == 'arm64' and info['Os'] == 'linux', 'Runtime identity differs')
    commit = capture(['git', 'rev-parse', 'HEAD']); tree = capture(['git', 'rev-parse', 'HEAD^{tree}'])
    output.mkdir(parents=True)
    source = output / 'linux-source'; build = output / 'linux-build'; build.mkdir()
    volume = 'buscraft-linux-recovery-' + uuid.uuid4().hex[:12]
    prefix = volume; containers = []; commands = []
    reference = dict(path=str(prior), runtime_binding_sha256=sha(prior / 'runtime-binding.json'),
                     commands_sha256=sha(prior / 'commands.json'),
                     reviewer_report_sha256=sha(prior / 'reviewer/result/report.json'),
                     failed_attempt_sha256=sha(prior / 'failure.json'))
    save(output / 'declaration.json', dict(schema='linux-dependency-recovery-declaration-v1',
         source_commit=commit, source_tree=tree, linux_image=image, kernel_volume=volume,
         runtime_reused=True, fresh_runtime_in_this_recovery=False, prior_attempt=reference,
         source_cache=str(cache), fresh_source_downloads=False, fresh_kernel_volume=True, scope=SCOPE))
    save(output / 'runtime-image.json', info)
    for name in ('runtime-binding.json', 'commands.json', 'failure.json'):
        (output / ('prior-' + name)).write_bytes((prior / name).read_bytes())

    def logged(name, command, cwd=ROOT):
        with (output / (name + '.log')).open('x') as stream:
            result = subprocess.run(command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT)
        commands.append(dict(name=name, command=command, returncode=result.returncode,
                             log_sha256=sha(output / (name + '.log'))))
        save(output / 'commands.json', commands)
        require(result.returncode == 0, name + ' failed; logs retained')

    def phase(name, arguments, network, kernel=False):
        container = prefix + '-' + name; containers.append(container)
        command = docker + ['create', '--name', container, '--init', '--platform', 'linux/arm64',
            '--network', network, '--read-only', '--cpus', '6', '--memory', '6g',
            '--tmpfs', '/tmp:rw,nosuid,nodev,size=512m,mode=1777',
            '--mount', 'type=bind,source=' + str(source) + ',target=/work',
            '--mount', 'type=bind,source=' + str(build) + ',target=/work/build',
            '--mount', 'type=bind,source=' + str(cache) + ',target=/source-cache,readonly',
            '--workdir', '/work', '--env', 'PYTHONDONTWRITEBYTECODE=1', '--env', 'PYTHONUNBUFFERED=1',
            '--env', 'GIT_CONFIG_NOSYSTEM=1', '--env', 'GIT_CONFIG_GLOBAL=/dev/null',
            '--env', 'GIT_CONFIG_COUNT=1', '--env', 'GIT_CONFIG_KEY_0=safe.directory',
            '--env', 'GIT_CONFIG_VALUE_0=/work']
        if kernel:
            command += ['--mount', 'type=volume,source=' + volume + ',target=/kernel-work']
        command += ['--entrypoint', 'python3', image, '-B', '-m', 'experiments.release_integration.run'] + arguments
        logged(name + '-create', command)
        save(output / (name + '-container.json'), json.loads(capture(docker + ['inspect', container])))
        try:
            logged(name + '-execute', docker + ['start', '--attach', container])
        finally:
            save(output / (name + '-final.json'), json.loads(capture(docker + ['inspect', container])))

    try:
        logged('clone', ['git', '-c', 'core.hooksPath=/dev/null', 'clone', '--no-hardlinks', '--no-checkout', str(ROOT), str(source)])
        logged('checkout', ['git', 'checkout', '--detach', commit], source)
        logged('remove-clone-origin', ['git', 'remote', 'remove', 'origin'], source)
        require(not (source / 'build').exists(), 'Clone contains old build inputs')
        (source / 'build').mkdir()
        logged('kernel-volume-create', docker + ['volume', 'create', volume])
        save(output / 'kernel-volume.json', json.loads(capture(docker + ['volume', 'inspect', volume])))
        print(json.dumps(dict(output=str(output), image=image, kernel_volume=volume)), flush=True)
        phase('prepare', ['--prepare', '--source-cache', '/source-cache'], 'bridge')
        phase('linux', ['--run', '--allow-verified-source-cache', '--output', 'build/linux-release-01', '--runtime-image', image], 'none', True)
        from experiments.release_integration.run import validate_release, PHASES
        report = validate_release(build / 'linux-release-01', build_root=build, source_root=source)
        require(len(report['phases']) == len(PHASES) == 25, 'Incomplete Linux qualification')
        require(not capture(['git', 'status', '--porcelain', '--untracked-files=all'], source), 'Execution source changed')
        completion = dict(schema='linux-dependency-recovery-completion-v1', status='passed',
            source_commit=commit, source_tree=tree, linux_image=image,
            linux_report_sha256=sha(build / 'linux-release-01/report.json'),
            fresh_source_downloads=False, source_acquisition=report['source_acquisition'],
            runtime_reused=True, prior_attempt=reference, kernel_volume=volume, scope=SCOPE,
            physical_execution=False, published=False, submitted=False)
        save(output / 'completion.json', completion)
        print('Linux dependency recovery passed all 25 phases.', flush=True)
    except BaseException as error:
        save(output / 'failure.json', dict(error=repr(error), source_commit=commit, commands=commands))
        raise
    finally:
        cleanup = []
        for container in containers:
            r = subprocess.run(docker + ['rm', '--force', container], capture_output=True, text=True)
            cleanup.append(dict(container=container, returncode=r.returncode, detail=r.stdout + r.stderr))
        save(output / 'cleanup.json', dict(containers=cleanup, kernel_volume_retained=volume))


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    main()
