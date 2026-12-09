#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reproduce the unchanged Linux control-host recovery experiment locally."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
DEPENDENCY_COMMIT = 'c23ef8aecb6926b8cb5cf50fa44df7f374e9a855'
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GIT_NO_REPLACE_OBJECTS='1',
           GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
# Every Docker command explicitly selects the inspected local endpoint.
for _name in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'):
    ENV.pop(_name, None)


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def utc():
    return datetime.now(timezone.utc).isoformat()


def git(root, *args):
    return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null',
        '-c', 'core.fsmonitor=false', *args], cwd=root, env=ENV)


def checkout_identity(root):
    """Check actual tracked bytes, including files hidden by index flags."""
    require(git(root, 'rev-parse', '--show-toplevel').decode().strip() == str(root),
            'Run from the repository containing this command')
    require(git(root, 'rev-parse', '--is-shallow-repository').strip() == b'false',
            'A full-history checkout is required by the dependency setup')
    require(not git(root, 'status', '--porcelain=v1', '--untracked-files=all').strip(),
            'Commit source changes and remove untracked source files before reproduction')
    commit = git(root, 'rev-parse', 'HEAD').decode().strip()
    tree = git(root, 'rev-parse', 'HEAD^{tree}').decode().strip()
    algorithm = git(root, 'rev-parse', '--show-object-format').decode().strip()
    files = {}
    for entry in git(root, 'ls-tree', '-rz', '--full-tree', commit).split(b'\0'):
        if not entry:
            continue
        metadata, raw_name = entry.split(b'\t', 1)
        mode, kind, identity = metadata.decode().split()
        name = os.fsdecode(raw_name)
        path = root / name
        require(kind == 'blob' and mode in ('100644', '100755') and
                path.is_file() and not path.is_symlink(), 'Nonregular tracked source: ' + name)
        data = path.read_bytes()
        actual = hashlib.new(algorithm, b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        require(actual == identity, 'Tracked source differs from committed bytes: ' + name)
        files[name] = hashlib.sha256(data).hexdigest()
    require(files, 'Empty source checkout')
    return dict(schema='stalled-host-linux-source-identity-v1', commit=commit, tree=tree,
                clean=True, tracked_files=files)


def output_path(root, value):
    candidate = Path(value)
    require(not candidate.is_absolute() and len(candidate.parts) >= 2 and
            candidate.parts[0] == 'build' and '..' not in candidate.parts and
            not any(c in value for c in (':', ',', '\\', '\n', '\r')),
            'Output must be a new relative directory under build/')
    path = root / candidate
    require(not path.exists() and not path.is_symlink(), 'Refusing existing output: ' + str(path))
    build = root / 'build'
    require(not build.is_symlink() and build.resolve() in path.resolve().parents,
            'Output must resolve inside this checkout build directory')
    require(root in path.resolve().parents, 'Output escapes this checkout')
    return path


def recovery_inputs(path, completion):
    """Accept the separately qualified Linux-only recovery, without relabeling it."""
    sys.path.insert(0, str(ROOT))
    from tools.check_race_window_dependencies import validate_completion_report
    require(not (path / 'failure.json').exists(), 'Recovery retains a failed completion')
    declaration = read(path / 'declaration.json')
    image = completion.get('linux_image', '')
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', image) is not None,
            'Recovery runtime image is not immutable')
    report_path = path / 'linux-build/linux-release-01/report.json'
    require(sha(report_path) == completion.get('linux_report_sha256'), 'Recovery Linux report changed')
    report = read(report_path)
    validate_completion_report(completion, report, image)
    require(declaration.get('schema') == 'linux-dependency-recovery-declaration-v1' and
            declaration.get('source_commit') == completion['source_commit'] and
            declaration.get('source_tree') == completion['source_tree'] and
            declaration.get('linux_image') == image and
            declaration.get('scope') == completion['scope'] and
            declaration.get('fresh_kernel_volume') is True and
            declaration.get('fresh_source_downloads') is False and
            declaration.get('runtime_reused') is completion.get('runtime_reused') is True and
            declaration.get('fresh_runtime_in_this_recovery') is False,
            'Recovery declaration or acquisition scope differs')
    volume = completion.get('kernel_volume', '')
    require(isinstance(volume, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', volume) and
            volume == declaration.get('kernel_volume'), 'Recovery kernel volume differs')
    recorded_volume = read(path / 'kernel-volume.json')
    cleanup = read(path / 'cleanup.json')
    cleaned = cleanup.get('containers', [])
    require(isinstance(recorded_volume, list) and len(recorded_volume) == 1 and
            recorded_volume[0].get('Name') == volume and
            cleanup.get('kernel_volume_retained') == volume and
            len(cleaned) == 2 and {c.get('container') for c in cleaned} ==
            {volume + '-prepare', volume + '-linux'} and
            all(c.get('returncode') == 0 for c in cleaned),
            'Recovery kernel volume was not retained cleanly')
    runtime = read(path / 'runtime-image.json')
    require((runtime.get('Id'), runtime.get('Os'), runtime.get('Architecture')) ==
            (image, 'linux', 'arm64'), 'Recovery image identity differs')
    prior = completion.get('prior_attempt')
    require(isinstance(prior, dict) and prior == declaration.get('prior_attempt'),
            'Prior failed attempt binding differs')
    for name, key in [('runtime-binding.json', 'runtime_binding_sha256'),
                      ('commands.json', 'commands_sha256'), ('failure.json', 'failed_attempt_sha256')]:
        require(sha(path / ('prior-' + name)) == prior.get(key), 'Prior attempt receipt changed: ' + name)
    prior_runtime = read(path / 'prior-runtime-binding.json')
    require(prior_runtime.get('linux_image') == image and
            prior_runtime.get('base_fresh_runtime') is True and
            prior_runtime.get('linux_build_cache_disabled') is True,
            'Reused runtime differs from the recorded earlier build')
    for name in ('reviewer', 'linux-runtime-build'):
        commands = [c for c in read(path / 'prior-commands.json') if c.get('name') == name]
        require(len(commands) == 1 and commands[0].get('returncode') == 0,
                'Earlier runtime phase did not pass: ' + name)
    artifacts = path / 'linux-build/linux-integration-01'
    require(artifacts.is_dir(), 'Qualified recovery artifacts are missing')
    return dict(release=path, runtime_image=image, kernel_volume=volume, artifacts=artifacts,
                dependency_mode='existing separately qualified cached-source Linux rebuild',
                completion_schema=completion['schema'],
                receipt_files=('completion.json', 'declaration.json', 'kernel-volume.json',
                    'cleanup.json', 'runtime-image.json', 'prior-runtime-binding.json',
                    'prior-commands.json', 'prior-failure.json', 'linux-build/linux-release-01/report.json'))


def dependency_inputs(path, allow_verified_source_cache=False):
    require(path.is_absolute() and path.is_dir(), '--dependency-release must be an absolute directory')
    path = path.resolve()
    require(not any(c in str(path) for c in (',', '\n', '\r')), 'Unsupported dependency mount path')
    completion = read(path / 'completion.json')
    if completion.get('schema') == 'linux-dependency-recovery-completion-v1':
        require(allow_verified_source_cache,
                'Cached-source dependency recovery requires --allow-verified-source-cache')
        return recovery_inputs(path, completion)
    runtime = read(path / 'runtime-binding.json')
    lifecycle = read(path / 'lifecycle.json')
    declaration = read(path / 'declaration.json')
    require(completion.get('schema') == 'consolidated-reviewer-completion-v1' and
            completion.get('status') == 'passed', 'Dependency qualification did not pass')
    require(completion.get('source_commit') == DEPENDENCY_COMMIT,
            'Use the documented pinned historical dependency checkout')
    require(declaration.get('schema') == 'consolidated-reviewer-declaration-v1' and
            declaration.get('source_commit') == completion['source_commit'] and
            declaration.get('source_tree') == completion['source_tree'] and
            declaration.get('fresh_runtime') is True and
            declaration.get('no_preexisting_build_inputs') is True,
            'Dependency declaration does not record the documented clean build')
    image = runtime.get('linux_image', '')
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', image) is not None and
            image == completion.get('linux_image') and
            runtime.get('base_image') == completion.get('base_image') and
            runtime.get('base_fresh_runtime') is True and
            runtime.get('linux_build_cache_disabled') is True,
            'Runtime binding differs from the accepted fresh dependency release')
    volume = lifecycle.get('kernel_volume', '')
    require(isinstance(volume, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', volume) and
            lifecycle.get('kernel_volume_retained') is True and lifecycle.get('failure') is None,
            'Successful retained kernel volume is missing from lifecycle.json')
    recorded_volume = read(path / 'kernel-volume.json')
    require(isinstance(recorded_volume, list) and len(recorded_volume) == 1 and
            recorded_volume[0].get('Name') == volume,
            'Kernel volume creation record differs from lifecycle.json')
    artifacts = path / 'linux-build/linux-integration-01'
    require(artifacts.is_dir(), 'Qualified dependency artifacts are missing')
    return dict(release=path, runtime_image=image, kernel_volume=volume, artifacts=artifacts,
                dependency_mode='existing separately qualified historical fresh build',
                completion_schema=completion['schema'],
                receipt_files=('completion.json', 'runtime-binding.json', 'lifecycle.json',
                               'declaration.json', 'kernel-volume.json'))


def local_endpoint(context, endpoint, override=None):
    require(context and endpoint.startswith('unix:///') and len(endpoint) > len('unix:///') and
            not any(c in endpoint for c in ('\n', '\r')),
            'A local Unix-socket Docker endpoint is required')
    require(not override or override == endpoint,
            'DOCKER_HOST differs from the selected local Docker context; unset the override')
    return ['docker', '--host', endpoint]


def freeze_source(root, destination, identity):
    sys.path.insert(0, str(root))
    from experiments.stalled_host_linux.run import sources
    from tools.check_race_window_dependencies import CHECKER_SOURCES
    names = set(sources()) | set(CHECKER_SOURCES) | {'tools/stalled_host_linux_evidence.py'}
    destination.mkdir()
    for name in sorted(names):
        require(name in identity['tracked_files'], 'Execution source is not committed: ' + name)
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target)
        require(sha(target) == identity['tracked_files'][name], 'Source changed while freezing: ' + name)
    return {name: sha(destination / name) for name in sorted(names)}


def same_dependency(before, after):
    # Timestamps differ; every provenance and supplied-byte identity must agree.
    return {k: v for k, v in before.items() if k != 'checked_at_utc'} == {
        k: v for k, v in after.items() if k != 'checked_at_utc'}


def audit_run(run, output):
    """Run with frozen source; check executable binding before observing wires."""
    from tools.stalled_host_linux_evidence import binding, reaudit
    bound = binding(run)
    freeze = read(run / 'freeze.json')
    fixture = read(run / 'dependency/fixture-build.json')
    require(fixture['exit_code'] == 0 and fixture['fixture_sha256'] == freeze['fixture_sha256'] and
            fixture['kernel_image_sha256'] == freeze['kernel_sha256'] and
            fixture['kernel_config_sha256'] == freeze['kernel_config_sha256'] ==
            sha(run / 'dependency/kernel.config'), 'Fixture/kernel build receipt differs from frozen inputs')
    require(fixture['kernel_build_access'] == 'read-only', 'Kernel build was not read-only')
    for name, digest in fixture['sources'].items():
        require(sha(run / 'source' / name) == digest, 'Fixture build source differs: ' + name)
    result = reaudit(run)
    save(output, result)
    require([case['id'] for case in result['cases']] == ['healthy', 'lost-third'],
            'Independent observer did not qualify both declared cases')
    for case in result['cases']:
        control = case['controls']
        require(case['audit']['status'] == 'passed' and control['passed'] is True and
                control['rejected_count'] == len(control['tests']) == 11 and
                len({test['name'] for test in control['tests']}) == 11 and
                all(test['rejected'] for test in control['tests']),
                'Independent observer or its 22 total controls failed')
    return bound


def report_text(receipt, output):
    lines = ['# Stalled control host: fresh Linux reproduction', '',
             'Status: **' + receipt['status'] + '**', '',
             'Source commit: `' + receipt.get('source_commit', 'unavailable') + '`.', '',
             ('Dependencies were reused from a separately qualified Linux rebuild with verified cached source bytes. '
              if receipt.get('dependency_mode') == 'existing separately qualified cached-source Linux rebuild' else
              'Dependencies were reused from the separately completed historical clean build. ') +
             'This command rebuilds the repaired fixture and guest, then runs two Linux boots '
             'and two isolated UART references. It does not rebuild the runtime or kernel.', '']
    if receipt['status'] == 'passed':
        audit = read(output / 'audit.json')
        for case in audit['cases']:
            observed = case['audit']
            count = observed['uart']['complete_frames_lower_bound']
            results = observed['guest_results']
            lines.append('- ' + case['id'] + ': initial errno ' + str(results[0]['errno']) +
                         ', retry errno ' + str(results[1]['errno']) +
                         '; UART equals its isolated reference (at least ' + str(count) + ' complete frames).')
            if case['id'] == 'lost-third':
                lines.append('  Deadline release: %.6f ms after the first SCL hold.' %
                             (observed['release_latency_ps'] / 1_000_000_000))
        lines += ['', 'The stale RESUME left pads released; selected-engine STOP/START rearm '
                  'enabled the successful retry. All 22 corrupted-evidence controls were rejected.', '']
    else:
        lines += ['Failure: ' + receipt.get('failure', 'incomplete execution'), '',
                  'Keep this output directory. Correct the cause and choose a new output for another attempt.', '']
    lines += ['Inspect `receipt.json`, `commands.json`, `audit.json` (when produced), '
              'and the raw logs under `run/healthy/` and `run/lost-third/`.', '',
              'This uses real Linux I2C_RDWR and an explicit digital bus model. It is not '
              'a physical timing, board, silicon, MCP23017-driver recovery or Tempo Linux measurement.', '']
    return '\n'.join(lines)


def reproduce(dependency, output, root=ROOT, allow_verified_source_cache=False):
    root = root.resolve()
    require(not any(c in str(root) for c in (',', '\n', '\r')), 'Unsupported checkout mount path')
    out = output_path(root, output)
    out.mkdir(parents=True, exist_ok=False)
    receipt = dict(schema='stalled-host-linux-reproduction-v1', status='running',
                   started_at_utc=utc(), dependency_release=str(dependency), failure=None,
                   dependency_mode='existing separately qualified historical fresh build',
                   execution_mode='new fixture and guest builds, two Linux boots, two isolated UART references')
    commands = []
    docker = None
    container_prefix = 'stalled-linux-' + uuid.uuid4().hex[:12]
    containers = []
    save(out / 'receipt.json', receipt)

    def logged(name, command, cwd=root):
        print(name.replace('-', ' ').capitalize() + ' ...', flush=True)
        start = time.monotonic()
        path = out / (name + '.log')
        with path.open('w') as stream:
            try:
                process = subprocess.Popen([str(x) for x in command], cwd=cwd, env=ENV,
                                           stdout=stream, stderr=subprocess.STDOUT)
                code = process.wait()
            except BaseException as error:
                stream.write(repr(error) + '\n')
                code = None
                if 'process' in locals():
                    if process.poll() is None:
                        process.terminate()
                    try:
                        if docker and '--name' in command:
                            container_name = command[command.index('--name') + 1]
                            cleanup_record = dict(container=container_name, exit_code=None)
                            try:
                                cleanup = subprocess.run(docker + ['rm', '--force', container_name], env=ENV,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
                                cleanup_record.update(exit_code=cleanup.returncode, output=cleanup.stdout)
                            except (OSError, subprocess.SubprocessError) as cleanup_error:
                                cleanup_record['error'] = repr(cleanup_error)
                            finally:
                                save(out / 'interrupted-container-cleanup.json', cleanup_record)
                    finally:
                        try:
                            process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                raise
            finally:
                commands.append(dict(name=name, command=[str(x) for x in command],
                                     exit_code=locals().get('code'), elapsed_seconds=time.monotonic()-start,
                                     log=path.name))
                save(out / 'commands.json', commands)
        require(code == 0, name + ' failed; see ' + str(path))
        return path.read_text().strip()

    def container(docker, image, source, target, artifacts, volume, arguments, release=None):
        name = container_prefix + '-' + str(len(containers) + 1)
        containers.append(name)
        command = docker + ['run', '--rm', '--name', name, '--network', 'none', '--platform', 'linux/arm64',
            '--cpus', '6', '--memory', '5g', '--workdir', '/work',
            '--mount', 'type=bind,source=' + str(source) + ',target=/work,readonly',
            '--mount', 'type=bind,source=' + str(target) + ',target=/out',
            '--mount', 'type=bind,source=' + str(artifacts) + ',target=/artifacts,readonly',
            '--mount', 'type=volume,source=' + volume + ',target=/kernel-work,readonly',
            '--env', 'PYTHONPATH=/work', '--env', 'PYTHONDONTWRITEBYTECODE=1',
            '--env', 'STALLED_RUNTIME_ID=' + image]
        if release:
            command += ['--mount', 'type=bind,source=' + str(release) + ',target=/dependency-release,readonly']
        return command + ['--entrypoint', 'python3', image, '-B'] + arguments

    try:
        before = checkout_identity(root)
        save(out / 'source-before.json', before)
        receipt.update(source_commit=before['commit'], source_tree=before['tree'])
        inputs = dependency_inputs(dependency, allow_verified_source_cache)
        release, image, volume, artifacts = (inputs[k] for k in
            ('release', 'runtime_image', 'kernel_volume', 'artifacts'))
        receipt.update(dependency_release=str(release), runtime_image=image,
                       kernel_volume=volume, artifacts=str(artifacts),
                       dependency_mode=inputs['dependency_mode'],
                       dependency_completion_schema=inputs['completion_schema'])
        (out / 'dependency-receipts').mkdir()
        for name in inputs['receipt_files']:
            copied = out / 'dependency-receipts' / name
            copied.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(release / name, copied)
        source = out / 'source'
        receipt['source_snapshot'] = freeze_source(root, source, before)
        context_command = ['docker']
        if os.environ.get('DOCKER_CONTEXT'):
            context_command += ['--context', os.environ['DOCKER_CONTEXT']]
        context = logged('docker-context', context_command + ['context', 'show'])
        endpoint = logged('docker-endpoint', ['docker', 'context', 'inspect', context,
                                             '--format', '{{.Endpoints.docker.Host}}'])
        docker = local_endpoint(context, endpoint, os.environ.get('DOCKER_HOST'))
        receipt['local_docker_endpoint'] = endpoint
        actual = logged('docker-image', docker + ['image', 'inspect', image,
                          '--format', '{{.Id}} {{.Os}} {{.Architecture}}'])
        require(actual == image + ' linux arm64', 'Runtime must be the accepted immutable Linux ARM64 image')
        actual_volume = logged('docker-volume', docker + ['volume', 'inspect', volume, '--format', '{{.Name}}'])
        require(actual_volume == volume, 'Kernel volume name differs')
        save(out / 'receipt.json', receipt)
        check = ['/work/tools/check_race_window_dependencies.py', '--dependency-binding',
                 '/dependency-release/completion.json', '--artifacts', '/artifacts',
                 '--runtime-image', image, '--kernel-build', '/kernel-work/build']
        logged('dependency-check-before', container(docker, image, source, out, artifacts, volume,
            check + ['--output', '/out/dependency-binding-before.json'], release))
        from tools.check_race_window_dependencies import CHECKER_SOURCES
        require(read(out / 'dependency-binding-before.json')['checker_source_sha256'] ==
                {name: receipt['source_snapshot'][name] for name in CHECKER_SOURCES},
                'Dependency check did not use the frozen checker and validators')
        fixture = out / 'fixture'
        fixture.mkdir()
        logged('fixture-build', container(docker, image, source, fixture, artifacts, volume,
               ['/work/experiments/stalled_host_linux/build_fixture.py']))
        built = read(fixture / 'fixture-build.json')
        require(built['kernel_config_sha256'] == sha(artifacts / 'kernel-artifacts/config'),
                'Fixture kernel config differs from the qualified boot artifacts')
        run = out / 'run'
        logged('prepare', [sys.executable, '-I', '-B', source / 'experiments/stalled_host_linux/run.py',
               'prepare', '--output', run, '--artifacts', artifacts, '--fixture', fixture / 'kernel_fixture.ko',
               '--phase', 'measured', '--runtime-image', image])
        require(sha(run / 'dependency/fixture-build.json') == sha(fixture / 'fixture-build.json') and
                sha(run / 'binaries/kernel_fixture.ko') == sha(fixture / 'kernel_fixture.ko'),
                'Prepared fixture differs from its new build')
        require(read(run / 'freeze.json')['source_parent_commit'] == before['commit'],
                'Source commit changed during preparation')
        logged('linux-and-uart', container(docker, image, run / 'source', run, artifacts, volume,
               ['-m', 'experiments.stalled_host_linux.run', 'run', '--output', '/out',
                '--artifacts', '/artifacts', '--timeout', '300']))
        logged('observation-audit-and-controls', [sys.executable, '-I', '-B', '-c',
            'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); '
            'from experiments.stalled_host_linux.reproduce import audit_run; '
            'audit_run(Path(sys.argv[2]), Path(sys.argv[3]))', source, run, out / 'audit.json'])
        logged('dependency-check-after', container(docker, image, source, out, artifacts, volume,
            check + ['--output', '/out/dependency-binding-after.json'], release))
        require(same_dependency(read(out / 'dependency-binding-before.json'),
                                read(out / 'dependency-binding-after.json')),
                'Dependency provenance or bytes changed during execution')
        for name in inputs['receipt_files']:
            require(sha(release / name) == sha(out / 'dependency-receipts' / name),
                    'Dependency receipt changed during execution: ' + name)
        after = checkout_identity(root)
        save(out / 'source-after.json', after)
        require(before == after, 'Source checkout changed during execution')
        require(all(sha(source / name) == digest for name, digest in receipt['source_snapshot'].items()),
                'Frozen execution source changed')
        require(sha(run / 'dependency/fixture-build.json') == sha(fixture / 'fixture-build.json') and
                sha(run / 'binaries/kernel_fixture.ko') == sha(fixture / 'kernel_fixture.ko'),
                'Fixture build changed during execution')
        receipt['status'] = 'passed'
        report_text(receipt, out)  # Rendering is part of successful completion.
    except BaseException as error:
        receipt.update(status='failed', failure=str(error) or repr(error))
        print('Reproduction failed: ' + receipt['failure'], file=sys.stderr, flush=True)
    finally:
        if 'before' in locals() and not (out / 'source-after.json').exists():
            try:
                save(out / 'source-after.json', checkout_identity(root))
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                receipt['source_after_error'] = str(error)
        receipt['finished_at_utc'] = utc()
        receipt['records'] = {str(path.relative_to(out)): sha(path) for path in sorted(out.rglob('*.json'))
            if path.is_file() and path != out / 'receipt.json' and
            ('source' not in path.relative_to(out).parts) and
            ('wire' not in path.relative_to(out).parts)}
        for path in sorted(out.glob('*.log')):
            receipt['records'][path.name] = sha(path)
        for name in ('run/dependency/kernel.config', 'fixture/fixture-build.log',
                     'run/dependency/fixture-build.log', 'run/guest-build.log'):
            if (out / name).is_file():
                receipt['records'][name] = sha(out / name)
        if (out / 'commands.json').exists():
            receipt['commands_sha256'] = sha(out / 'commands.json')
        save(out / 'receipt.json', receipt)
        (out / 'report.md').write_text(report_text(receipt, out))
        print('Report: ' + str(out / 'report.md'), flush=True)
        print('Receipt: ' + str(out / 'receipt.json'), flush=True)
    return 0 if receipt['status'] == 'passed' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dependency-release', type=Path, required=True,
                        help='absolute directory of the documented completed historical clean dependency build')
    parser.add_argument('--output', required=True, help='new output directory relative to this checkout: build/NEW')
    parser.add_argument('--allow-verified-source-cache', action='store_true',
                        help='explicitly accept a separately qualified Linux-only cached-source recovery')
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(InterruptedError('terminated')))
    try:
        return reproduce(args.dependency_release, args.output,
                         allow_verified_source_cache=args.allow_verified_source_cache)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
