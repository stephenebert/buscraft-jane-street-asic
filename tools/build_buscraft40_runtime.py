#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build and qualify a fresh local ARM64 runtime from the pinned recipes.

Network access is used only during the two no-cache image builds. Qualification
and application execution are offline. The receipt identifies the newly built
images; their IDs need not equal an earlier machine's locally built images.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.package_buscraft40 import encode, read, require, sha

SCHEMA = 'buscraft40-fresh-runtime-v1'
RECIPES = {
    'demo/reviewer/Dockerfile': 'c332232f75382775031117fbc951fa11c87e81dbaa327b95e283fb5eae78240e',
    'demo/reviewer/install-runtime.py': 'b000ffc34906825a319d3578888444b59e97a36c6d1a135ca454a3812bfce4d2',
    'demo/reviewer/runtime-manifest.json': '3e9a5cfa8334aceeea671f97f9e725b3bf11b5aa0fb08cc87dfd905c67144668',
    'demo/reviewer/vvp-base-python.sh': '6d3ec1a26104df28e9d01d85a82d4867f549c9d789e78b053e4642d1bb77c129',
    'experiments/release_integration/Dockerfile': 'ae4430d61bab3e3d505c193f6d951c2cb15db59a92b37813ef36d4bc8781b680',
}
LINUX_PACKAGES = {
    'qemu-system-arm': '1:7.2+dfsg-7+deb12u18+b3',
    'busybox-static': '1:1.35.0-4+deb12u1+b1', 'cpio': '2.13+dfsg-7.1',
    'flex': '2.6.4-8.2', 'bison': '2:3.8.2+dfsg-1+b1', 'bc': '1.07.1-3',
    'libssl-dev': '3.0.20-1~deb12u2', 'libelf-dev': '0.188-2.1',
    'device-tree-compiler': '1.6.1-4+b1', 'xz-utils': '5.4.1-1+deb12u2',
}
PROBE = r'''
import hashlib, importlib.metadata, json, pathlib, platform, subprocess
def capture(command):
    p=subprocess.run(command,capture_output=True,text=True,timeout=30)
    if p.returncode: raise RuntimeError(str(command)+p.stdout+p.stderr)
    return (p.stdout+p.stderr).strip()
root=pathlib.Path('/opt/reviewer')
manifest=json.loads((root/'runtime-manifest.json').read_text())
installed=json.loads((root/'installed-versions.json').read_text())
commands={'python':['/usr/local/bin/python','--version'], 'cc':['/usr/bin/cc','--version'],
          'make':['/usr/bin/make','--version'], 'iverilog':['/opt/oss-cad-suite/bin/iverilog','-V'],
          'vvp':['/opt/oss-cad-suite/bin/vvp','-V']}
packages=list(manifest['debian']['packages'])+EXTRA_PACKAGES
result={'platform':platform.system()+'/'+platform.machine(), 'python_version':platform.python_version(),
 'runtime_manifest_sha256':hashlib.sha256((root/'runtime-manifest.json').read_bytes()).hexdigest(),
 'installed':installed, 'suite_version':pathlib.Path('/opt/oss-cad-suite/VERSION').read_text().strip(),
 'packages':{p:capture(['dpkg-query','--show','--showformat=${Version}',p]) for p in packages},
 'python_packages':{p['name']:importlib.metadata.version(p['name']) for p in manifest['python_packages']},
 'tool_versions':{n:capture(c) for n,c in commands.items()},
 'qemu_version':capture(['qemu-system-aarch64','--version']),
 'vvp_launcher_sha256':hashlib.sha256((root/'icarus-bin/vvp').read_bytes()).hexdigest()}
print(json.dumps(result,sort_keys=True))
'''.replace('EXTRA_PACKAGES', repr(list(LINUX_PACKAGES)))


def image_id(value):
    require(isinstance(value, str) and re.fullmatch(r'sha256:[0-9a-f]{64}', value), 'invalid immutable image ID')
    return value


def local_environment(endpoint):
    require(endpoint.startswith('unix:///') and Path(endpoint[7:]).is_socket(),
            'a local Docker Unix socket is required')
    env = dict(os.environ)
    for name in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'):
        env.pop(name, None)
    return env


def build_commands(directory, endpoint, reviewer_tag, linux_tag, reviewer_image=None):
    directory = Path(directory)
    docker = ['docker', '--host', endpoint]
    commands = [('reviewer', docker + ['build', '--platform', 'linux/arm64', '--no-cache', '--pull',
        '--iidfile', str(directory/'reviewer.iid'), '--tag', reviewer_tag,
        '--file', str(directory/'recipes/demo/reviewer/Dockerfile'), str(directory/'recipes/demo/reviewer')])]
    if reviewer_image is not None:
        commands.append(('linux', docker + ['build', '--platform', 'linux/arm64', '--no-cache',
            '--build-arg', 'REVIEWER_IMAGE='+reviewer_tag, '--iidfile', str(directory/'linux.iid'),
            '--tag', linux_tag, '--file', str(directory/'recipes/experiments/release_integration/Dockerfile'),
            str(directory/'recipes/experiments/release_integration')]))
    return commands


def validate_probe(probe, manifest):
    require(probe['platform'] == 'Linux/aarch64' and probe['python_version'] == manifest['python']['version'],
            'runtime platform or Python differs')
    require(probe['runtime_manifest_sha256'] == RECIPES['demo/reviewer/runtime-manifest.json'],
            'installed runtime manifest differs')
    require(probe['packages'] == dict(manifest['debian']['packages'], **LINUX_PACKAGES),
            'required Debian package versions differ')
    require(probe['python_packages'] == {p['name']:p['version'] for p in manifest['python_packages']},
            'required Python package versions differ')
    installed = probe['installed']
    require(installed['schema'] == 'protocol-emulator-reviewer-installed-v4' and
            installed['platform'] == 'linux/arm64' and
            installed['runtime_manifest_sha256'] == probe['runtime_manifest_sha256'] and
            installed['oss_archive_sha256'] == manifest['oss_cad_suite']['sha256'] and
            probe['suite_version'] == manifest['oss_cad_suite']['version_file'], 'CAD installation binding differs')
    require(installed['locked_packages'] == manifest['debian']['packages'] and
            installed['python_packages'] == probe['python_packages'], 'installed package receipt differs')
    require(set(probe['tool_versions']) == {'python','cc','make','iverilog','vvp'} and
            all(installed['tool_versions'][n] == v for n,v in probe['tool_versions'].items()),
            'live compiler/simulator versions differ from install receipt')
    require(probe['qemu_version'].splitlines()[0] ==
            'QEMU emulator version 7.2.22 (Debian 1:7.2+dfsg-7+deb12u18+b3)', 'QEMU version differs')
    require(probe['vvp_launcher_sha256'] == installed['eeprom_vvp_launcher_sha256'] ==
            RECIPES['demo/reviewer/vvp-base-python.sh'], 'simulator launcher differs')


def inspect_image(image, endpoint, env):
    result = subprocess.run(['docker','--host',endpoint,'image','inspect',image],
                            env=env, capture_output=True, text=True, check=True)
    items = json.loads(result.stdout)
    require(len(items) == 1, 'ambiguous image inspection')
    value = items[0]
    require(value['Os'] == 'linux' and value['Architecture'] == 'arm64', 'image is not Linux ARM64')
    return {key:value[key] for key in ('Id','Os','Architecture','RootFS','RepoDigests')}


def probe_image(image, endpoint, env):
    command = ['docker','--host',endpoint,'run','--rm','--network','none','--platform','linux/arm64',
               '--entrypoint','python3',image_id(image),'-c',PROBE]
    run = subprocess.run(command, env=env, capture_output=True, text=True, timeout=180)
    require(run.returncode == 0, 'runtime probe failed: '+run.stderr[-2000:])
    return json.loads(run.stdout)


def validate_record(record, directory):
    require(record.get('schema') == SCHEMA and record.get('status') == 'passed', 'runtime build did not pass')
    require(record.get('recipes') == RECIPES and record.get('fresh_install') is True,
            'runtime recipe identity or fresh-install claim differs')
    directory = Path(directory)
    for name, expected in RECIPES.items():
        require(sha(directory/'recipes'/name) == expected, 'captured runtime recipe differs: '+name)
    manifest = read(directory/'recipes/demo/reviewer/runtime-manifest.json')
    require(record['base_reference'] == manifest['base_image']['reference'], 'base image reference differs')
    image_id(record['reviewer_image']); image_id(record['linux_image'])
    require(record.get('parent_image_before_linux') == record['reviewer_image'],
            'Linux parent tag was not bound to the fresh immutable image')
    expected = build_commands(Path(record['build_directory']), record['docker_endpoint'],
                              record['reviewer_tag'], record['linux_tag'], record['reviewer_image'])
    require(len(record['commands']) == len(expected), 'runtime build command inventory differs')
    for row, (name, command) in zip(record['commands'], expected):
        require(row['name'] == name and row['command'] == command and row['exit_code'] == 0,
                'runtime build command differs')
        require(row['log'] == name+'-build.log' and sha(directory/row['log']) == row['log_sha256'],
                'runtime build log differs')
    for name in ('reviewer', 'linux'):
        require((directory/(name+'.iid')).read_text().strip() == record[name+'_image'], 'image ID file differs')
        require(record['images'][name]['Id'] == record[name+'_image'], 'image inspection differs')
    images = record['images']
    require(set(images) == {'base','reviewer','linux'} and all(
        i['Os']=='linux' and i['Architecture']=='arm64' for i in images.values()), 'runtime platform differs')
    base, parent, child = (images[n]['RootFS']['Layers'] for n in ('base','reviewer','linux'))
    require(len(base) < len(parent) < len(child) and parent[:len(base)] == base and child[:len(parent)] == parent,
            'image layer ancestry differs from pinned base and reviewer parent')
    require(any(v.endswith('@'+manifest['base_image']['index_digest']) or
                v.endswith('@'+manifest['base_image']['arm64_manifest_digest'])
                for v in images['base']['RepoDigests']), 'pinned base digest missing')
    validate_probe(record['probe'], manifest)
    return record['linux_image']


def verify_receipt(path, endpoint, live=True):
    path = Path(path).resolve()
    record = read(path)
    image = validate_record(record, path.parent)
    if live:
        env = local_environment(endpoint)
        actual = inspect_image(image, endpoint, env)
        require(actual['Id'] == image and actual['RootFS'] == record['images']['linux']['RootFS'],
                'local runtime image differs from qualified receipt')
        probe = probe_image(image, endpoint, env)
        validate_probe(probe, read(path.parent/'recipes/demo/reviewer/runtime-manifest.json'))
        require(probe == record['probe'], 'live runtime tools differ from qualified receipt')
    return image


def build(output, endpoint):
    output = Path(output).resolve()
    require(not output.exists(), 'use a new runtime output directory')
    env = local_environment(endpoint)
    output.mkdir(parents=True, exist_ok=False)
    for name, expected in RECIPES.items():
        require(sha(ROOT/name) == expected, 'runtime recipe changed: '+name)
        target = output/'recipes'/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/name, target)
    manifest = read(output/'recipes/demo/reviewer/runtime-manifest.json')
    suffix = uuid.uuid4().hex[:12]
    record = dict(schema=SCHEMA, status='running', recipes=RECIPES, fresh_install=True,
        build_directory=str(output), docker_endpoint=endpoint,
        reviewer_tag='buscraft40-reviewer:'+suffix, linux_tag='buscraft40-linux:'+suffix,
        base_reference=manifest['base_image']['reference'], commands=[])
    try:
        for role in ('reviewer','linux'):
            if role == 'linux':
                # BuildKit interprets a bare sha256: ID in FROM as a registry
                # name. Use our unique local tag, checking its immutable ID
                # before the build and its exact layer ancestry afterward.
                record['parent_image_before_linux'] = inspect_image(record['reviewer_tag'], endpoint, env)['Id']
                require(record['parent_image_before_linux'] == record['reviewer_image'],
                        'fresh parent tag changed before Linux build')
            planned = build_commands(output, endpoint, record['reviewer_tag'], record['linux_tag'],
                                     record.get('reviewer_image'))
            name, command = planned[-1]
            require(name == role, 'runtime build order differs')
            with (output/(name+'-build.log')).open('x') as log:
                result = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT)
            record['commands'].append(dict(name=name, command=command, exit_code=result.returncode,
                log=name+'-build.log', log_sha256=sha(output/(name+'-build.log'))))
            require(result.returncode == 0, name+' runtime build failed; see retained log')
            record[name+'_image'] = image_id((output/(name+'.iid')).read_text().strip())
            (output/'progress.json').write_bytes(encode(record))
        record['images'] = {name:inspect_image(value, endpoint, env) for name,value in
            [('base',record['base_reference']),('reviewer',record['reviewer_image']),('linux',record['linux_image'])]}
        record['probe'] = probe_image(record['linux_image'], endpoint, env)
        record['status'] = 'passed'
        validate_record(record, output)
        record['limits'] = ['Fresh no-cache runtime installation from pinned base, signed Debian snapshot and hash-pinned tools.',
                            'This builds runtime dependencies only. Restored kernel and fixture modules remain cached inputs.',
                            'Receipt and live image inspection establish local reproducibility, not remote attestation.']
    except Exception as error:
        record.update(status='failed', error=repr(error))
        raise
    finally:
        (output/'runtime.json').write_bytes(encode(record))
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--docker-endpoint', default='unix://'+str(Path.home()/'.docker/run/docker.sock'))
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.docker_endpoint), indent=2))


if __name__ == '__main__':
    main()
