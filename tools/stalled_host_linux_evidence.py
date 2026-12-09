#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package retained Linux recovery evidence, restore it, and repeat its observer.

No QEMU, simulator or network is used for verification. Use trusted project
packets: re-audit executes the Python observer preserved in the packet.
Generated simulator products, boot binaries and BusyBox convenience symlinks
are inventoried but omitted. The local executed run keeps them; this export
contains source and observations. Kernel Image and the cached runtime remain
external dependencies. Restoration cannot recheck omitted executable bytes.
"""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile

SCHEMA = 'stalled-host-linux-evidence-v1'
MANIFEST = 'EVIDENCE.json'
MAX_TOTAL = 512 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def safe(name):
    path = PurePosixPath(name)
    require(name and str(path) == name and not path.is_absolute() and
            '..' not in path.parts and '\\' not in name and '\x00' not in name,
            'unsafe archive path: ' + repr(name))


def inventory(run):
    files, omitted = {}, []
    for path in sorted(run.rglob('*')):
        name = path.relative_to(run).as_posix()
        safe(name)
        if path.is_symlink():
            target = str(path.readlink())
            require('/rootfs/bin/' in '/' + name and target == 'busybox',
                    'unexpected evidence symlink: ' + name)
            omitted.append(dict(path=name, reason='busybox_symlink', target=target))
        elif path.is_file():
            require(name != MANIFEST, 'reserved manifest filename')
            identity = dict(bytes=path.stat().st_size, sha256=sha(path))
            if path.name in ('guest', 'busybox', 'initramfs.cpio.gz') or path.suffix == '.ko':
                omitted.append(dict(path=name, reason='boot_binary', **identity))
            elif 'sim_build' in path.parts or '__pycache__' in path.parts or path.suffix in ('.pyc', '.o'):
                omitted.append(dict(path=name, reason='generated_product', **identity))
            else:
                files[name] = identity
        else:
            require(path.is_dir(), 'unexpected special file: ' + name)
    require(files and len(files) <= 4096 and sum(x['bytes'] for x in files.values()) <= MAX_TOTAL,
            'evidence size outside bounds')
    return files, omitted


def binding(run, omitted=None):
    def check_binary(name, expected):
        path = run / name
        if path.is_file():
            require(sha(path) == expected, 'executed binary identity differs: ' + name)
        else:
            item = (omitted or {}).get(name, {})
            require(item.get('reason') == 'boot_binary' and item.get('sha256') == expected,
                    'omitted binary identity differs: ' + name)
    freeze = json.loads((run / 'freeze.json').read_text())
    require(freeze['schema'] == 'stalled-host-linux-freeze-v1', 'wrong frozen source schema')
    actual = {p.relative_to(run / 'source').as_posix(): sha(p)
              for p in (run / 'source').rglob('*') if p.is_file()}
    require(actual == freeze['source_manifest'], 'retained source differs from freeze')
    retained_plan = json.loads((run / 'source/experiments/stalled_host_linux/plan.json').read_text())
    require(freeze['plan'] == retained_plan and
            [case['id'] for case in retained_plan['cases']] == ['healthy', 'lost-third'],
            'frozen plan differs or required cases are missing')
    executed = json.loads((run / 'execution.json').read_text())
    require(executed['sources_unchanged'] is True and
            [case['case'] for case in executed['cases']] == ['healthy', 'lost-third'],
            'runner rejected source preservation or did not complete both cases')
    check_binary('binaries/kernel_fixture.ko', freeze['fixture_sha256'])
    build = json.loads((run / 'guest-build.json').read_text())
    require(build['exit_code'] == 0, 'guest executable build failed')
    check_binary('binaries/guest', build['guest_sha256'])
    for spec, execution in zip(freeze['plan']['cases'], executed['cases']):
        case = run / spec['id']
        receipt = json.loads((case / 'execution.json').read_text())
        require(receipt == execution, 'case receipt differs from runner summary')
        require(receipt['simulator_passed'] and receipt['simulator_exit'] == 0 and
                receipt['qemu_exit'] == 0 and receipt['infrastructure_error'] is None,
                'incomplete executed case: ' + spec['id'])
        check_binary(spec['id'] + '/initramfs.cpio.gz', receipt['initramfs_sha256'])
        check_binary(spec['id'] + '/rootfs/guest', build['guest_sha256'])
        check_binary(spec['id'] + '/rootfs/kernel_fixture.ko', freeze['fixture_sha256'])
    return dict(source_files=len(actual), freeze_sha256=sha(run / 'freeze.json'),
                kernel_sha256=freeze['kernel_sha256'], cached_runtime=freeze['image'])


def reaudit(run):
    code = r'''
import json,sys
from pathlib import Path
run=Path(sys.argv[1]);sys.path.insert(0,str(run/'source'))
from experiments.stalled_host_linux.audit import audit,controls
freeze=json.loads((run/'freeze.json').read_text());cases=[]
for spec in freeze['plan']['cases']:
    case=run/spec['id'];wire=case/'wire'
    args=(wire/'observations.json',wire/'isolated.json',case/'console.log',spec)
    observed=audit(*args)
    if observed['status']!='passed':raise ValueError(observed)
    negative=controls(*args)
    if not negative['passed']:raise ValueError(negative)
    cases.append(dict(id=spec['id'],audit=observed,controls=negative))
print(json.dumps(dict(schema='stalled-host-linux-restored-audit-v1',cases=cases)))
'''
    result = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(run.resolve())],
                            capture_output=True, text=True, timeout=180)
    require(result.returncode == 0, 'retained observer failed:\n' + result.stderr)
    return json.loads(result.stdout)


def package(run, archive, index):
    require(run.is_dir() and not archive.exists() and not index.exists(),
            'input must exist and outputs must be new')
    require(run.resolve() not in archive.resolve().parents, 'archive is inside input')
    bound = binding(run)
    audit = reaudit(run)
    files, omitted = inventory(run)
    manifest = dict(schema=SCHEMA, files=files, omitted=omitted, binding=bound,
                    observer=audit, scope='source_and_observations_with_omitted_binary_identities')
    archive.parent.mkdir(parents=True, exist_ok=True)
    with archive.open('xb') as stream, gzip.GzipFile(filename='', fileobj=stream, mode='wb', mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode='w', format=tarfile.USTAR_FORMAT) as tar:
            for name in [MANIFEST, *files]:
                data = encoded(manifest) if name == MANIFEST else (run / name).read_bytes()
                item = tarfile.TarInfo(name)
                item.size, item.mode, item.mtime = len(data), 0o644, 0
                tar.addfile(item, io.BytesIO(data))
    require(inventory(run) == (files, omitted) and binding(run) == bound,
            'evidence changed during export')
    record = dict(schema=SCHEMA, archive=archive.name, archive_sha256=sha(archive),
                  archive_bytes=archive.stat().st_size, files=len(files), omitted=len(omitted),
                  manifest_sha256=hashlib.sha256(encoded(manifest)).hexdigest(), binding=bound)
    index.write_bytes(encoded(record))
    return record


def verify(archive, index, destination):
    require(not destination.exists(), 'restore destination must be new')
    record = json.loads(index.read_text())
    require(record['schema'] == SCHEMA and sha(archive) == record['archive_sha256'] and
            archive.stat().st_size == record['archive_bytes'], 'archive identity differs')
    with gzip.open(archive, 'rb') as stream:
        payload = stream.read(MAX_TOTAL + 8 * 1024 * 1024 + 1)
    require(len(payload) <= MAX_TOTAL + 8 * 1024 * 1024, 'expanded archive too large')
    with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
        members = tar.getmembers()
        require(1 < len(members) <= 4097 and len({m.name for m in members}) == len(members),
                'invalid or duplicate archive members')
        data = {}
        for member in members:
            safe(member.name)
            require(member.isfile() and 0 <= member.size <= MAX_TOTAL,
                    'nonregular or oversized member')
            data[member.name] = tar.extractfile(member).read()
        require(MANIFEST in data, 'missing manifest')
        raw_manifest = data.pop(MANIFEST)
        require(hashlib.sha256(raw_manifest).hexdigest() == record['manifest_sha256'],
                'manifest identity differs')
        manifest = json.loads(raw_manifest)
        require(manifest['schema'] == SCHEMA and set(data) == set(manifest['files']),
                'wrong schema or evidence set')
        require(sum(map(len, data.values())) <= MAX_TOTAL, 'total evidence too large')
        for name, raw in data.items():
            require(manifest['files'][name] == dict(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest()),
                    'member identity differs: ' + name)
        omissions = {item['path']: item for item in manifest['omitted']}
        require(len(omissions) == len(manifest['omitted']), 'duplicate omission')
        for name in omissions:
            safe(name)
            require(name not in data, 'omitted file is also retained')
    destination.mkdir(parents=True)
    for name, raw in data.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    require(binding(destination, omissions) == manifest['binding'],
            'restored source or omitted-binary identity record differs')
    observed = reaudit(destination)
    require(observed == manifest['observer'], 'restored observation or control audit differs')
    return dict(schema=SCHEMA, status='verified', restored_files=len(data),
                observer_controls_rerun=sum(x['controls']['rejected_count'] for x in observed['cases']),
                cases=[dict(id=x['id'], status=x['audit']['status']) for x in observed['cases']],
                simulation_rerun=False, qemu_boot_rerun=False, external_kernel_rechecked=False,
                omitted_boot_binaries_rechecked=False,
                archive_sha256=sha(archive), binding=manifest['binding'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['package', 'verify'])
    parser.add_argument('--run', type=Path)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--index', type=Path, required=True)
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--receipt', type=Path)
    args = parser.parse_args()
    result = (package(args.run, args.archive, args.index) if args.operation == 'package'
              else verify(args.archive, args.index, args.destination))
    if args.receipt:
        require(not args.receipt.exists(), 'receipt already exists')
        args.receipt.write_bytes(encoded(result))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
