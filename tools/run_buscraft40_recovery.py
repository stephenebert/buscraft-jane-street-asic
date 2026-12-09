#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the five recovery application cases from restored, pinned Linux inputs.

Rebuilds guests and RTL, then boots the real kernel for every case. The kernel
and fixture module are verified cached inputs; no kernel build volume is used.
Use --runtime-receipt after building a fresh qualified ARM64 runtime. Omitting
it retains the historical cached-image option.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.package_buscraft40 import CORE, LINUX_IMAGE, read, require, safe_name, sha
from experiments.clock40_recovery.run import derive, observe


def verify_inputs(evidence):
    evidence = Path(evidence).resolve()
    manifest = read(evidence / 'packet-manifest.json')
    require(manifest['core_sha256'] == CORE, 'packet uses a different core')
    names = ['dependencies/recovery/kernel-artifacts/' + n for n in ('Image', 'config')]
    names += ['dependencies/recovery/fixture/' + n for n in
              ('kernel_fixture.ko', 'fixture-build.json', 'fixture-build.log')]
    for name in names:
        item, path = manifest['files'][name], evidence / name
        require(item['type'] == 'file' and path.is_file() and not path.is_symlink()
                and sha(path) == item['sha256'] and path.stat().st_size == item['bytes'],
                'restored recovery dependency differs: ' + name)
    receipt = read(evidence / names[-2])
    require(receipt['exit_code'] == 0 and
            sha(evidence / names[0]) == receipt['kernel_image_sha256'] and
            sha(evidence / names[1]) == receipt['kernel_config_sha256'] and
            sha(evidence / names[2]) == receipt['fixture_sha256'], 'kernel and module receipt differ')
    return evidence / 'dependencies/recovery'


def source_identity(root, evidence, expected):
    """Identify this source tree without accidentally using an ancestor repo."""
    root, evidence = Path(root).resolve(), Path(evidence).resolve()
    for name, digest in expected.items():
        safe_name(name)
        path = root/name
        require(path.is_file() and not path.is_symlink() and sha(path) == digest,
                'execution source differs: '+name)
    if (root/'.git').exists():
        env = dict(os.environ)
        for name in tuple(env):
            if name.startswith('GIT_'):
                env.pop(name)
        def git(*arguments):
            return subprocess.check_output(['git',*arguments],cwd=root,env=env,text=True).strip()
        require(Path(git('rev-parse','--show-toplevel')).resolve() == root,
                'Git root is not the execution source root')
        commit = git('rev-parse','HEAD')
        result = dict(kind='git-checkout',commit=commit,
                      tracked_status=git('status','--porcelain','--untracked-files=no'))
    else:
        packet = read(evidence/'packet-manifest.json')
        require(packet.get('core_sha256') == CORE, 'source packet hardware differs')
        for name, digest in expected.items():
            entry = packet['files'].get('source/'+name)
            require(isinstance(entry,dict) and entry.get('type') == 'file' and
                    entry.get('sha256') == digest and entry.get('bytes') == (root/name).stat().st_size,
                    'source archive does not match evidence packet: '+name)
        result = dict(kind='verified-packet-source',commit=packet.get('source_commit'),
                      packet_manifest_sha256=sha(evidence/'packet-manifest.json'))
    require(isinstance(result['commit'],str) and re.fullmatch('[0-9a-f]{40}',result['commit']),
            'invalid source commit identity')
    result['files_sha256'] = dict(expected)
    return result


def bind_prepare_identity(source, derivation, identity):
    """Adapt provenance only in the isolated execution copy, with exact hashes."""
    name = 'experiments/application_recovery_paths/run.py'
    path = Path(source)/name
    before = sha(path)
    require(derivation['derived_sources'][name] == before, 'derived prepare source differs')
    text = path.read_text()
    old = "subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()"
    require(text.count(old) == 1, 'prepare identity anchor changed')
    text = text.replace(old,repr(identity['commit']),1)
    old_note = 'Exact measured files bound by source_manifest, not commit alone.'
    note = 'Exact measured files bound by source_manifest; parent identity from '+identity['kind']+'.'
    require(text.count(old_note) == 1, 'prepare identity note changed')
    path.write_text(text.replace(old_note,note,1))
    derivation['changes'].append(dict(path=name,original_sha256=before,derived_sha256=sha(path),
                                     reason='Bind parent source identity without ancestor Git discovery.'))
    derivation['derived_sources'][name] = sha(path)
    derivation['source_identity'] = identity
    (Path(source)/'derivation.json').write_text(json.dumps(derivation,indent=2)+'\n')
    return note


def commands(source, output, inputs, endpoint, runtime=LINUX_IMAGE):
    """Use only local Docker, no network, no dependency build volume."""
    docker = ['docker', '--host', endpoint]
    prepare = [sys.executable, '-I', '-B', str(source / 'experiments/application_recovery_paths/run.py'),
               'prepare', '--output', str(output / 'run'), '--artifacts', str(inputs),
               '--fixture', str(inputs / 'fixture/kernel_fixture.ko'), '--phase', 'measured',
               '--runtime-image', runtime]
    execute = docker + ['run', '--rm', '--network', 'none', '--platform', 'linux/arm64',
        '--cpus', '2', '--memory', '3g', '--workdir', '/work',
        '--mount', 'type=bind,source=' + str(output / 'run/source') + ',target=/work,readonly',
        '--mount', 'type=bind,source=' + str(output / 'run') + ',target=/out',
        '--mount', 'type=bind,source=' + str(inputs) + ',target=/artifacts,readonly',
        '--env', 'PYTHONPATH=/work', '--env', 'PYTHONDONTWRITEBYTECODE=1',
        '--env', 'STALLED_RUNTIME_ID=' + runtime,
        '--entrypoint', 'python3', runtime, '-B', '-m', 'experiments.application_recovery_paths.run',
        'run', '--output', '/out', '--artifacts', '/artifacts', '--timeout', '600']
    audit = [sys.executable, '-B', '-m', 'experiments.application_recovery_paths.verify',
             str(output / 'run'), '--output', str(output / 'audit.json'),
             '--kernel-image', str(inputs / 'kernel-artifacts/Image')]
    return [('runtime', docker + ['image', 'inspect', runtime, '--format', '{{.Id}} {{.Os}} {{.Architecture}}']),
            ('prepare', prepare), ('linux-and-uart', execute), ('independent-audit', audit)]


def run(evidence, output, endpoint, runtime_receipt=None):
    require(endpoint.startswith('unix:///') and Path(endpoint[7:]).is_socket(),
            'a local Docker Unix socket is required')
    inputs = verify_inputs(evidence)
    runtime = LINUX_IMAGE
    if runtime_receipt is not None:
        from tools.build_buscraft40_runtime import verify_receipt
        runtime = verify_receipt(runtime_receipt, endpoint)
    output = Path(output).resolve()
    require(not output.exists() and (ROOT / 'build').resolve() in output.parents,
            'use a new output directory inside checkout build/')
    output.mkdir(parents=True, exist_ok=False)
    source = output / 'source'
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    for name in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH', 'PYTHONPATH'):
        env.pop(name, None)
    executed = []
    report = dict(schema='buscraft40-restored-recovery-v1', status='running', clock_hz=40_000_000,
                  core_sha256=CORE, runtime=runtime, cached_kernel_and_fixture=True,
                  kernel_volume_used=False, commands=executed, helper_sha256=sha(__file__),
                  restored_packet_manifest_sha256=sha(Path(evidence) / 'packet-manifest.json'),
                  python_executable=sys.executable, cached_runtime=runtime_receipt is None,
                  runtime_build_receipt_sha256=None if runtime_receipt is None else sha(runtime_receipt))
    try:
        derivation = derive(source, 40_000_000)
        expected = dict(derivation['original_sources'])
        for name in ('tools/run_buscraft40_recovery.py','tools/package_buscraft40.py',
                     'tools/build_buscraft40_runtime.py'):
            expected[name] = sha(ROOT/name)
        identity = source_identity(ROOT,evidence,expected)
        note = bind_prepare_identity(source,derivation,identity)
        report['source_identity'] = identity
        for name, command in commands(source, output, inputs, endpoint, runtime):
            with (output / (name + '.log')).open('x') as log:
                result = subprocess.run(command, cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT)
            executed.append(dict(name=name, command=command, exit_code=result.returncode))
            require(result.returncode == 0, name + ' failed; retain log')
            if name == 'runtime':
                require((output / 'runtime.log').read_text().strip() == runtime + ' linux arm64',
                        'local runtime differs')
        report['observation'] = observe(output, 40_000_000)
        frozen = read(output/'run/freeze.json')
        require(frozen['source_parent_commit'] == identity['commit'] and frozen['source_identity_note'] == note,
                'prepared source identity differs')
        derived = read(source / 'derivation.json')
        require(all(sha(source / n) == h for n, h in derived['derived_sources'].items()),
                'derived source changed during execution')
        verify_inputs(evidence)
        report.update(status='passed', limits=['Fresh guests, RTL and QEMU execution using verified cached kernel and fixture.',
                      ('Historical cached runtime.' if runtime_receipt is None else
                       'Runtime freshly built and qualified by the supplied receipt; exact live image rechecked.'),
                      'No new kernel build. Functional simulation without SDF; no board or silicon measurement.'])
    except Exception as error:
        report.update(status='failed', error=repr(error))
        raise
    finally:
        (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--runtime-receipt', type=Path,
                        help='runtime.json from tools/build_buscraft40_runtime.py; checked against the live image')
    parser.add_argument('--docker-endpoint', default='unix://' + str(Path.home() / '.docker/run/docker.sock'))
    args = parser.parse_args()
    print(json.dumps(run(args.evidence, args.output, args.docker_endpoint, args.runtime_receipt), indent=2))


if __name__ == '__main__':
    main()
