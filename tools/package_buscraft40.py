#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build, verify and restore the additive 40 MHz evidence packet.

The evidence archive stores identical files once. Restoration recreates their
original relative paths without changing a receipt. The separately supplied
physical archive is copied unchanged and checked against its original manifest.
Verification establishes byte identity and dependency closure, not a fresh
simulation, tool installation or fabrication signoff.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'buscraft40-evidence-packet-v1'
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
CORE = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
PHYSICAL_SHA = 'c225a64148e8b62b0dc7d913ca111946cb394e18d2bfebefadb8baea90776e5a'
PHYSICAL_MANIFEST_SHA = '3b5a9ea7b89504d76d21273091fcbc12e73ab7bda0d761e13b64f09fb49da561'
PHYSICAL_NAME = 'hardware_margin_20261029_evidence.tar.gz'
EVIDENCE_NAME = 'buscraft40-evidence.tar.gz'
MANIFESTS = {
    'build/byte-ops-clock40-final-20261029-01/evidence-manifest.json':
        'b0ecb6f23b5a3c0d7333d1c5f8bafe7e6a3eec95c40f2042108202454eda4ff6',
    'build/checksum-routed-final-20261030-01/evidence-manifest.json':
        '98f928a6f54ee93782b82bbe6c4ed99d2f9cf0d8875711edc2d11af47bbb078f',
}
LINUX_IMAGE = 'sha256:7d05ca9eaa9251de4bdcc00abf357c9c7e5fa8b860bbc763aa0a2d416decb21e'
KERNEL_ARCHIVE_SHA = 'ed4d93d76fcab65e489069efb987bd0dc375d8a6b6a721a9d4c7e8039389c52c'
DEPENDENCY_COMPLETION_SHA = '25e1f6605e5ac15f6e308c1044e6451a7e5c070303c73d82cdc4dc81c718ebfe'
GPIO_FREEZE_SHA = '8e8108ed82b836dbc3b2bf5184daa6574e3d8aacfaf6689403f1207769ee6421'
MAX31855_BINARIES = {
    'Image': '9b323796f5300a3978520c34f07652392626852a02d1f07488005dbe7233ae86',
    'config': 'a50d0ada971026ba2eba3a3ac38766e314ad477530a461da9d9d37ce3317f507',
    'kernel_fixture.ko': 'ca7605c1562b7637a2868479387d75f1a5e4ff132052c9e150d63cba10e4fa58',
}
GENERIC_UTILITY_SHA = '005a430d0577a197db6ab6b344ab53c7d7b679a15bd30cab241f624d2e6872e6'
BUILD_BINDING_SHA = '510f2aac70d0bb434b20903191aecd6d1a609d26c2664af45abe6781ca4f1c52'
RTL = {'flex_core.v': CORE,
       'flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
       'flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(stream):
    value = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        value.update(chunk)
    return value.hexdigest()


def sha(path):
    with Path(path).open('rb') as stream:
        return digest(stream)


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def read(path):
    return decode(Path(path).read_bytes())


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key: ' + key)
        result[key] = value
    return result


def decode(data):
    return json.loads(data, object_pairs_hook=unique_pairs)


def safe_name(value):
    require(isinstance(value, str) and value and '\\' not in value and '\x00' not in value,
            'invalid relative path')
    parts = value.split('/')
    require(all(p not in ('', '.', '..') for p in parts) and not value.startswith('/'),
            'unsafe relative path: ' + value)
    return value


def hash_value(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value), 'invalid SHA256')
    return value


def validate_files(files):
    require(isinstance(files, dict) and files, 'empty or invalid file inventory')
    for name, entry in files.items():
        safe_name(name)
        require(isinstance(entry, dict), 'invalid file record')
        for parent in PurePosixPath(name).parents:
            require(str(parent) == '.' or str(parent) not in files, 'file/directory path collision')
        if entry.get('type') == 'file':
            require(set(entry) == {'type', 'sha256', 'bytes', 'mode'}, 'invalid regular file fields')
            hash_value(entry['sha256'])
            require(type(entry['bytes']) is int and entry['bytes'] >= 0, 'invalid byte length')
            require(entry['mode'] in (0o644, 0o755), 'invalid file permissions')
        else:
            require(set(entry) == {'type', 'target'} and entry['type'] == 'symlink',
                    'invalid symlink fields')
            # Evidence rootfs aliases point to a sibling regular busybox file.
            # No chained, absolute or parent-traversing links are accepted.
            target = safe_name(entry['target'])
            target_name = str(PurePosixPath(name).parent / target)
            require(files.get(target_name, {}).get('type') == 'file',
                    'link target is not an included regular file: ' + name)
    return files


class Inventory:
    def __init__(self):
        self.files = {}
        self.blobs = {}

    def add(self, name, path, expected=None):
        safe_name(name)
        path = Path(path)
        if path.is_symlink():
            target = os.readlink(path)
            if expected is not None:
                require(expected.get('type') == 'symlink' and expected['target'] == target,
                        'historical link differs: ' + name)
                require(expected['target_sha256'] == hashlib.sha256(target.encode()).hexdigest()
                        and expected['bytes'] == len(target.encode()), 'link receipt differs')
            entry = dict(type='symlink', target=target)
        else:
            require(path.is_file(), 'missing regular input: ' + str(path))
            value = sha(path)
            size = path.stat().st_size
            if expected is not None:
                require(expected['sha256'] == value and expected['bytes'] == size,
                        'historical file differs: ' + name)
            entry = dict(type='file', sha256=value, bytes=size,
                         mode=0o755 if path.stat().st_mode & 0o111 else 0o644)
            self.blobs.setdefault(value, path)
        require(name not in self.files or self.files[name] == entry, 'conflicting logical path: ' + name)
        self.files[name] = entry

    def tree(self, name, path):
        path = Path(path)
        require(path.is_dir() and not path.is_symlink(), 'missing input tree: ' + str(path))
        for item in sorted(path.rglob('*')):
            if '__pycache__' in item.parts or item.suffix == '.pyc':
                continue
            if item.is_file() or item.is_symlink():
                self.add(name + '/' + str(item.relative_to(path)), item)


def load_historical(inventory, root):
    for name, expected in MANIFESTS.items():
        path = root / name
        require(sha(path) == expected, 'historical manifest differs: ' + name)
        inventory.add('project/' + name, path)
        entries = read(path)['files']
        if isinstance(entries, list):
            require(len({e['path'] for e in entries}) == len(entries), 'duplicate historical path')
            entries = {e['path']: e for e in entries}
        for relative, entry in entries.items():
            safe_name(relative)
            inventory.add('project/' + relative, root / relative, entry)
    for name in ('build/clock40-linux-20261029-01', 'build/controller40-functional-20261029-01'):
        inventory.tree('project/' + name, root / name)


def dependencies(inventory, root, linux_dependency, scale_build):
    completion = linux_dependency / 'completion.json'
    require(sha(completion) == DEPENDENCY_COMPLETION_SHA, 'Linux dependency receipt differs')
    inventory.add('dependencies/linux/completion.json', completion)
    kernel = linux_dependency / 'linux-build/linux-integration-01'
    require(sha(kernel / 'linux-50bdc4d.tar.gz') == KERNEL_ARCHIVE_SHA, 'kernel source archive differs')
    inventory.add('dependencies/linux/linux-50bdc4d.tar.gz', kernel / 'linux-50bdc4d.tar.gz')
    recovery = root / 'build/clock40-recovery-20261029-01/40000000/source/build/execution'
    receipt = read(recovery / 'fixture/fixture-build.json')
    for name, key in (('Image', 'kernel_image_sha256'), ('config', 'kernel_config_sha256')):
        path = kernel / 'kernel-artifacts' / name
        require(sha(path) == receipt[key], 'recovery kernel binding differs')
        inventory.add('dependencies/recovery/kernel-artifacts/' + name, path)
    for name in ('kernel_fixture.ko', 'fixture-build.json', 'fixture-build.log'):
        inventory.add('dependencies/recovery/fixture/' + name, recovery / 'fixture' / name)
    require(sha(recovery / 'fixture/kernel_fixture.ko') == receipt['fixture_sha256'],
            'recovery fixture binding differs')
    gpio = root / 'build/clock40-linux-20261029-01/run-01'
    require(sha(gpio / 'dependency-freeze.json') == GPIO_FREEZE_SHA, 'GPIO dependency freeze differs')
    inventory.add('dependencies/gpio/freeze.json', gpio / 'dependency-freeze.json')
    for name in ('kernel_fixture.ko', 'artifacts/kernel-artifacts/Image',
                 'artifacts/kernel-artifacts/regmap-i2c.ko',
                 'artifacts/driver-modules/edge_snapshot/pinctrl-mcp23s08.ko',
                 'artifacts/driver-modules/edge_snapshot/pinctrl-mcp23s08_i2c.ko'):
        inventory.add('dependencies/gpio/' + name, gpio / name)
    sensor = root / 'build/max31855-clock40-20261029-01/full-01'
    for name, expected in MAX31855_BINARIES.items():
        path = sensor / 'build/constants/binaries' / name
        require(sha(path) == expected, 'sensor kernel input differs: ' + name)
        inventory.add('dependencies/max31855/binaries/' + name, path)
    inventory.add('dependencies/max31855/original-kernel-build.json',
                  sensor / 'dependency-source/original-kernel-build.json')
    inventory.tree('dependencies/max31855/upstream-original', sensor / 'dependency-source/upstream-original')
    require(sha(scale_build / 'iio_generic_buffer') == GENERIC_UTILITY_SHA, 'scale utility differs')
    for name in ('build.json', 'iio_generic_buffer'):
        inventory.add('dependencies/max31855/scale/' + name, scale_build / name)
    for name in ('patched', 'include'):
        inventory.tree('dependencies/max31855/scale/' + name, scale_build / name)


def current_source(inventory, root):
    command = ['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard']
    names = subprocess.check_output(command, cwd=root).decode().split('\0')
    prefixes = ('tools/', 'experiments/', 'src/', 'test/', 'demo/asic-bringup/',
                'demo/linux-host/', 'demo/reviewer/', '.github/', 'LICENSE', 'NOTICE', 'requirements',
                'Dockerfile', 'info.yaml', 'config.json', 'Makefile')
    for name in sorted(set(n for n in names if n and n.startswith(prefixes))):
        path = root / name
        require(not path.is_symlink(), 'current source must not be a symlink')
        inventory.add('source/' + name, path)
    for name in ('hardware_margin_20261029.json', 'hardware_margin_20261029_manifest.json',
                 'clock40_adoption_20261029.json', 'byte_ops_clock40_applications_20261029.json',
                 'max31855_clock40_20261029.json', 'checksum_recovery_routed_20261030.json',
                 'buscraft40_build_binding.json'):
        inventory.add('source/results/' + name, root / 'results' / name)
    require(sha(root / 'src/flex_core.v') == CORE, 'current production core is not the qualified candidate')


def tar_bytes(archive, name, data, mode=0o644):
    member = tarfile.TarInfo(name)
    member.size, member.mode, member.mtime = len(data), mode, 0
    archive.addfile(member, io.BytesIO(data))


def write_bundle(path, manifest, blobs):
    validate_files(manifest['files'])
    with Path(path).open('xb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode='w|') as archive:
            tar_bytes(archive, 'manifest.json', encode(manifest))
            for value, source in sorted(blobs.items()):
                require(sha(source) == value, 'input changed while packaging: ' + str(source))
                member = tarfile.TarInfo('blobs/' + value)
                member.size, member.mode, member.mtime = Path(source).stat().st_size, 0o644, 0
                with Path(source).open('rb') as stream:
                    archive.addfile(member, stream)


def bundle_manifest(path):
    with tarfile.open(path, 'r|gz') as archive:
        member = next(iter(archive), None)
        require(member is not None and member.name == 'manifest.json' and member.isfile()
                and member.size <= 16 * 1024 * 1024, 'manifest must be the first regular member')
        manifest = decode(archive.extractfile(member).read())
    require(manifest.get('schema') == SCHEMA and manifest.get('baseline_commit') == BASELINE
            and manifest.get('core_sha256') == CORE, 'packet hardware identity differs')
    require(manifest.get('physical_archive') == {'name': PHYSICAL_NAME, 'sha256': PHYSICAL_SHA,
            'manifest_sha256': PHYSICAL_MANIFEST_SHA}, 'physical archive binding differs')
    validate_files(manifest['files'])
    require(all(n.startswith(('source/', 'project/', 'dependencies/')) for n in manifest['files']),
            'unexpected restoration namespace')
    return manifest


def verify_bundle(path):
    manifest = bundle_manifest(path)
    expected = {}
    for entry in manifest['files'].values():
        if entry['type'] == 'file':
            name = 'blobs/' + entry['sha256']
            require(name not in expected or expected[name] == entry['bytes'], 'conflicting blob size')
            expected[name] = entry['bytes']
    seen = set()
    with tarfile.open(path, 'r|gz') as archive:
        for member in archive:
            require(member.name not in seen and member.isfile(), 'duplicate or nonregular archive member')
            seen.add(member.name)
            if member.name == 'manifest.json':
                require(decode(archive.extractfile(member).read()) == manifest, 'manifest changed while reading')
                continue
            require(member.name in expected and member.size == expected[member.name], 'unexpected blob or length')
            require(digest(archive.extractfile(member)) == member.name.split('/')[1], 'blob digest differs')
    require(seen == {'manifest.json'} | set(expected), 'missing blob')
    return manifest


def get_blobs(bundle, values):
    found = {}
    with tarfile.open(bundle, 'r|gz') as archive:
        for member in archive:
            if member.name.startswith('blobs/') and member.name[6:] in values:
                require(member.size <= 16 * 1024 * 1024, 'unexpected metadata length')
                found[member.name[6:]] = archive.extractfile(member).read()
    require(set(found) == set(values), 'metadata blob missing')
    return found


def verify_build_sources(files, data, binding):
    for role in ('physical_record', 'physical_manifest'):
        expected = binding[role]
        require(files['source/' + expected['path']]['sha256'] == expected['sha256'],
                'packaged physical qualification differs: ' + role)
    for name, expected in RTL.items():
        require(files['source/src/' + name]['sha256'] == expected,
                'packaged RTL does not match qualified hardware: ' + name)
    metadata = decode(data[files['source/info.yaml']['sha256']])
    qualified = binding['members']['metadata']['content']
    for key in ('language', 'clock_hz', 'tiles', 'top_module', 'source_files'):
        require(metadata['project'][key] == qualified['project'][key], 'packaged hardware metadata differs: ' + key)
    require(metadata['yaml_version'] == qualified['yaml_version'] and metadata['pinout'] == qualified['pinout'],
            'packaged interface differs')
    require(not metadata['project'].get('analog_pins') and not metadata['project'].get('uses_3v3'),
            'packaged analog/voltage contract differs')
    config = decode(data[files['source/src/config.json']['sha256']])
    config.pop('//', None)
    generated = {'DESIGN_NAME', 'VERILOG_FILES', 'DIE_AREA', 'FP_DEF_TEMPLATE',
                 'VDD_PIN', 'GND_PIN', 'RT_MAX_LAYER'}
    require(config == {k:v for k,v in binding['members']['config']['content'].items() if k not in generated},
            'packaged physical configuration differs')


def verify_historical(files, data):
    for name, expected in MANIFESTS.items():
        require(files['project/' + name]['sha256'] == expected, 'original evidence manifest differs')
        entries = decode(data[expected])['files']
        if isinstance(entries, list):
            require(len({e['path'] for e in entries}) == len(entries), 'duplicate original evidence path')
            entries = {e['path']: e for e in entries}
        for path, item in entries.items():
            safe_name(path)
            included = files['project/' + path]
            if item.get('type') == 'symlink':
                require(included == {'type': 'symlink', 'target': item['target']},
                        'original evidence link differs: ' + path)
            else:
                require(included['type'] == 'file' and included['sha256'] == item['sha256']
                        and included['bytes'] == item['bytes'], 'original evidence bytes differ: ' + path)


def verify_physical(path, expected, destination=None, binding=None):
    require(sha(path) == PHYSICAL_SHA, 'qualified physical archive differs')
    require(expected.get('schema') == 'buscraft-evidence-files-v1' and
            isinstance(expected.get('files'), dict), 'invalid physical manifest')
    checked_inputs = set()
    bound_inputs = {} if binding is None else {x['archive_member']: x for x in binding['members'].values()}
    files, seen = expected['files'], set()
    for name in files:
        safe_name(name)
        for parent in PurePosixPath(name).parents:
            require(str(parent) == '.' or str(parent) not in files, 'physical path collision')
    with tarfile.open(path, 'r|gz') as archive:
        for member in archive:
            if member.name == 'manifest.json':
                require(member.isfile() and member.name not in seen, 'duplicate physical manifest')
                seen.add(member.name)
                data = archive.extractfile(member).read()
                require(hashlib.sha256(data).hexdigest() == PHYSICAL_MANIFEST_SHA and decode(data) == expected,
                        'embedded physical manifest differs')
                continue
            require(member.isfile() and member.name in files and member.name not in seen,
                    'unexpected physical archive member')
            seen.add(member.name)
            record = files[member.name]
            require(member.size == record['bytes'], 'physical member length differs')
            stream = archive.extractfile(member)
            if member.name in bound_inputs:
                original = stream.read()
                declared = bound_inputs[member.name]
                require(declared['bytes'] == len(original) and
                        declared['sha256'] == hashlib.sha256(original).hexdigest() and
                        declared['content'] == decode(original), 'compact build reference differs from archived input')
                checked_inputs.add(member.name)
                stream = io.BytesIO(original)
            if destination is None:
                value = digest(stream)
            else:
                target = destination / member.name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as output:
                    shutil.copyfileobj(stream, output)
                value = sha(target)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
            require(value == record['sha256'], 'physical member digest differs: ' + member.name)
    require(seen == set(files) | {'manifest.json'}, 'physical archive is incomplete')
    require(checked_inputs == set(bound_inputs), 'qualified build input is absent')


def verify(bundle, physical):
    manifest = verify_bundle(bundle)
    entry = manifest['files']['source/results/hardware_margin_20261029_manifest.json']
    require(entry['sha256'] == PHYSICAL_MANIFEST_SHA, 'original physical manifest differs')
    binding_entry = manifest['files']['source/results/buscraft40_build_binding.json']
    require(binding_entry['sha256'] == BUILD_BINDING_SHA, 'qualified build reference differs')
    needed = [entry['sha256'], binding_entry['sha256']]
    needed += [manifest['files'][p]['sha256'] for p in ('source/info.yaml', 'source/src/config.json')]
    require(manifest.get('historical_manifests') == MANIFESTS, 'historical evidence inventory differs')
    needed += list(MANIFESTS.values())
    data = get_blobs(bundle, set(needed))
    physical_manifest = decode(data[entry['sha256']])
    binding = decode(data[binding_entry['sha256']])
    require(binding['candidate_core_sha256'] == CORE and binding['frozen_baseline'] == BASELINE,
            'qualified hardware reference differs')
    verify_build_sources(manifest['files'], data, binding)
    verify_historical(manifest['files'], data)
    verify_physical(physical, physical_manifest, binding=binding)
    return dict(status='passed', schema=SCHEMA, bundle_sha256=sha(bundle), physical_sha256=sha(physical),
                files=len(manifest['files']), regular_files=sum(e['type'] == 'file' for e in manifest['files'].values()),
                physical_files=len(physical_manifest['files']), source_commit=manifest['source_commit'],
                core_sha256=CORE, scope='Integrity and complete original physical-member verification; no fresh simulation.')


def restore(bundle, physical, output):
    output = Path(output)
    require(not output.exists() and not output.is_symlink(), 'restore requires a new output directory')
    # Reject a symlink parent even when its current target happens to be safe.
    require(all(not p.is_symlink() for p in output.absolute().parents), 'restore parent must not be a symlink')
    report = verify(bundle, physical)
    manifest = bundle_manifest(bundle)
    output.mkdir(parents=True, exist_ok=False)
    blobs = output / '.blobs'
    blobs.mkdir()
    with tarfile.open(bundle, 'r|gz') as archive:
        for member in archive:
            if not member.name.startswith('blobs/'):
                continue
            target = blobs / member.name.split('/')[1]
            with target.open('xb') as stream:
                shutil.copyfileobj(archive.extractfile(member), stream)
            require(sha(target) == target.name, 'blob changed during restoration')
    for name, entry in sorted(manifest['files'].items()):
        if entry['type'] != 'file':
            continue
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        # Separate copies prevent edits to a source or dependency alias changing
        # the immutable observation stored under another logical path.
        with (blobs / entry['sha256']).open('rb') as source, target.open('xb') as stream:
            shutil.copyfileobj(source, stream)
        target.chmod(entry['mode'])
        require(sha(target) == entry['sha256'] and target.stat().st_size == entry['bytes'],
                'restored file differs: ' + name)
    for name, entry in sorted(manifest['files'].items()):
        if entry['type'] == 'symlink':
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(entry['target'])
    physical_manifest = read(output / 'source/results/hardware_margin_20261029_manifest.json')
    verify_physical(physical, physical_manifest, output / 'physical')
    shutil.rmtree(blobs)
    (output / 'packet-manifest.json').write_bytes(encode(manifest))
    (output / 'restore-receipt.json').write_bytes(encode(report))
    return report


def build(root, output, linux_dependency, scale_build, extra=()):
    root, output = root.resolve(), output.resolve()
    require(not output.exists(), 'preserve existing package directory')
    physical = root / 'results' / PHYSICAL_NAME
    require(sha(physical) == PHYSICAL_SHA, 'qualified physical archive differs')
    require(sha(root / 'results/hardware_margin_20261029_manifest.json') == PHYSICAL_MANIFEST_SHA,
            'original physical manifest differs')
    inventory = Inventory()
    load_historical(inventory, root)
    dependencies(inventory, root, linux_dependency.resolve(), scale_build.resolve())
    current_source(inventory, root)
    for name in extra:
        safe_name(name)
        require(name.startswith('build/'), 'additional evidence must be inside build/')
        path = root / name
        require(path.resolve().is_relative_to((root / 'build').resolve()) and not path.is_symlink(),
                'additional evidence escapes build/')
        if path.is_dir():
            inventory.tree('project/' + name, path)
        else:
            inventory.add('project/' + name, path)
    validate_files(inventory.files)
    manifest = dict(schema=SCHEMA, baseline_commit=BASELINE, core_sha256=CORE,
        source_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
        source_identity='Exact included source bytes are authoritative; working-tree edits are captured.',
        physical_archive=dict(name=PHYSICAL_NAME, sha256=PHYSICAL_SHA, manifest_sha256=PHYSICAL_MANIFEST_SHA),
        historical_manifests=MANIFESTS, linux_runtime_image=LINUX_IMAGE,
        additional_evidence=list(extra),
        files=inventory.files,
        limits=['Cached dependencies are included with source and recipes. No container image or kernel build volume is included.',
                'Recorded absolute paths remain unchanged. Their presence is provenance, not a portable execution command.',
                'Restoration verifies archived bytes. Fresh execution requires the documented tools and an independent output directory.',
                'Routed simulations are functional without SDF. No board or silicon measurements.'])
    output.mkdir(parents=True, exist_ok=False)
    write_bundle(output / EVIDENCE_NAME, manifest, inventory.blobs)
    shutil.copyfile(physical, output / PHYSICAL_NAME)
    report = verify(output / EVIDENCE_NAME, output / PHYSICAL_NAME)
    report.update(bundle_bytes=(output / EVIDENCE_NAME).stat().st_size,
                  physical_bytes=physical.stat().st_size,
                  logical_bytes=sum(e.get('bytes', 0) for e in inventory.files.values()),
                  unique_blob_bytes=sum(p.stat().st_size for p in inventory.blobs.values()))
    (output / 'package-receipt.json').write_bytes(encode(report))
    (output / 'SHA256SUMS').write_text(''.join(sha(output / name) + '  ' + name + '\n'
                                             for name in (EVIDENCE_NAME, PHYSICAL_NAME, 'package-receipt.json')))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    make = commands.add_parser('build')
    make.add_argument('--root', type=Path, default=ROOT)
    make.add_argument('--output', type=Path, required=True)
    make.add_argument('--linux-dependency-build', type=Path, required=True)
    make.add_argument('--scale-build', type=Path, required=True)
    make.add_argument('--add-evidence', action='append', default=[],
                      help='Additional exact file or directory under checkout build/; repeat as needed')
    for command in ('verify', 'restore'):
        sub = commands.add_parser(command)
        sub.add_argument('--bundle', type=Path, required=True)
        sub.add_argument('--physical', type=Path, required=True)
        if command == 'restore':
            sub.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'build':
        result = build(args.root, args.output, args.linux_dependency_build, args.scale_build, args.add_evidence)
    elif args.command == 'verify':
        result = verify(args.bundle, args.physical)
    else:
        result = restore(args.bundle, args.physical, args.output)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
