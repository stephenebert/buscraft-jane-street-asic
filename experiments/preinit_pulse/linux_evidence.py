#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retain four qualified Linux boots and independently re-audit their evidence.

All regular files, including initramfs and rootfs modules/guest, are retained.
Only generated simulator/cache files and inventoried rootfs/bin BusyBox links
are omitted. Restore never creates links. Use trusted project packets only:
the retained Python auditor executes; hashes establish consistency, not origin.
This does not boot Linux or rerun RTL, and the external kernel Image is not
included unless already present in the run. Incomplete runs must stay retained
separately; this exporter deliberately requires a complete qualified matrix.
"""
import argparse
import gzip
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.preinit_pulse.evidence import (
    MAX_FILES, MAX_FILE, MAX_TOTAL, MANIFEST, digest, encoded, omit, read, require, safe, sha,
)

SCHEMA = 'preinit-linux-evidence-v1'


def bindings(run):
    freeze, report = read(run/'freeze.json'), read(run/'audit.json')
    require(freeze.get('schema') == 'preinit-linux-freeze-v1', 'wrong Linux freeze schema')
    expected = freeze['source_manifest']
    require(type(expected) is dict and expected, 'missing frozen source manifest')
    actual = {p.relative_to(run/'source').as_posix():sha(p) for p in (run/'source').rglob('*')
              if p.is_file() and not omit(p.relative_to(run).as_posix())}
    require(actual == expected, 'retained Linux source differs from freeze')
    for name, value in freeze['programs'].items():
        safe(name)
        require(sha(run/'programs'/name) == value, 'frozen program differs: '+name)
    require({p.name for p in (run/'programs').iterdir()} == set(freeze['programs']), 'extra program')
    for name, key in (('guest', 'guest_sha256'), ('kernel_fixture.ko', 'fixture_sha256')):
        require(sha(run/'binaries'/name) == freeze['input_binaries'][key], 'frozen binary differs: '+name)
    ids = [case['id'] for case in freeze['cases']]
    require(len(ids) == len(set(ids)) == 4, 'require four distinct declared Linux boots')
    for name in ids:
        safe(name)
    require(report.get('status') == 'qualified' and report.get('failures') == [] and
            [case['id'] for case in report['cases']] == ids, 'complete qualified Linux matrix required')
    require(report['expectations_matched'] == all(case['expectation_outcome'] == 'matched'
                                                for case in report['cases']), 'inconsistent expectations')
    return dict(source_files=len(actual), cases=len(ids), freeze_sha256=sha(run/'freeze.json'),
                audit_sha256=sha(run/'audit.json'))


def reaudit(run):
    # -I ignores ambient PYTHONPATH; the sole import root is the retained source.
    script = run/'source/experiments/preinit_pulse/linux_run.py'
    launch = ('import runpy,sys; sys.path.insert(0,sys.argv[1]); '
              'p=sys.argv[2]; sys.argv=sys.argv[2:]; runpy.run_path(p,run_name="__main__")')
    command = [sys.executable, '-I', '-B', '-c', launch, str(run/'source'), str(script),
               'audit', '--output', str(run)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=240)
    require(result.returncode == 0, 'retained full Linux audit failed:\n'+result.stderr)
    report = json.loads(result.stdout)
    require(report['cases'] == read(run/'audit.json')['cases'], 're-audited Linux cases differ')
    require(all(not case['observations_only'] and case['omitted_boot_binaries_rechecked']
                for case in report['cases']), 'full boot-binary checks did not run')
    return report


def collect(run):
    files, omissions = {}, []
    for path in sorted(run.rglob('*')):
        name = path.relative_to(run).as_posix()
        safe(name)
        if path.is_symlink():
            parts = path.relative_to(run).parts
            target = os.readlink(path)
            require(len(parts) == 4 and parts[1:3] == ('rootfs', 'bin') and target == 'busybox',
                    'unexpected evidence symlink: '+name)
            omissions.append(dict(path=name, kind='busybox_symlink', target=target))
            continue
        if path.is_dir():
            continue
        require(path.is_file() and name != MANIFEST, 'nonregular or reserved evidence path')
        if omit(name):
            omissions.append(dict(path=name, kind='generated_file', bytes=path.stat().st_size, sha256=sha(path)))
        else:
            require(path.stat().st_size <= MAX_FILE, 'oversized evidence file')
            files[name] = path.read_bytes()
    require(len(files) <= MAX_FILES and sum(map(len, files.values())) <= MAX_TOTAL, 'packet too large')
    return files, omissions


def pack(run, archive):
    run, archive = run.resolve(), archive.absolute()
    require(run.is_dir() and not archive.exists() and run not in archive.parents,
            'run must exist; archive must be new and outside run')
    files, omissions = collect(run)
    binding = bindings(run)
    reaudit(run)
    manifest = dict(schema=SCHEMA, files={n:dict(bytes=len(v), sha256=digest(v)) for n,v in files.items()},
                    omitted=omissions, binding=binding)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with archive.open('xb') as stream, gzip.GzipFile(filename='', fileobj=stream, mode='wb', mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode='w', format=tarfile.USTAR_FORMAT) as tar:
            for name, data in [(MANIFEST, encoded(manifest)), *files.items()]:
                item = tarfile.TarInfo(name)
                item.size, item.mode, item.mtime = len(data), 0o644, 0
                item.uid = item.gid = 0
                item.uname = item.gname = ''
                tar.addfile(item, io.BytesIO(data))
    require(bindings(run) == binding and collect(run) == (files, omissions), 'run changed during export')
    return dict(schema=SCHEMA, status='packed', files=len(files), omitted_files=len(omissions),
                archive_sha256=sha(archive), bytes=archive.stat().st_size)


def unpack(archive):
    with gzip.open(archive, 'rb') as stream:
        payload = stream.read(MAX_TOTAL+16*1024*1024+1)
    require(len(payload) <= MAX_TOTAL+16*1024*1024, 'archive exceeds extraction bound')
    with tarfile.open(fileobj=io.BytesIO(payload), mode='r:') as tar:
        members = tar.getmembers()
        require(1 < len(members) <= MAX_FILES+1, 'invalid member count')
        require(len({m.name for m in members}) == len(members), 'duplicate archive member')
        files = {}
        for member in members:
            safe(member.name)
            require(member.isfile() and 0 <= member.size <= MAX_FILE, 'unsafe archive member')
            files[member.name] = tar.extractfile(member).read()
        end = max(m.offset_data+((m.size+511)//512)*512 for m in members)
        require(not any(payload[end:]), 'hidden data after tar members')
    require(MANIFEST in files, 'missing archive manifest')
    manifest = json.loads(files.pop(MANIFEST))
    require(manifest.get('schema') == SCHEMA and type(manifest.get('files')) is dict, 'invalid manifest')
    require(set(files) == set(manifest['files']), 'missing or extra archive member')
    require(sum(map(len, files.values())) <= MAX_TOTAL, 'archive payload too large')
    for name, data in files.items():
        require(manifest['files'][name] == dict(bytes=len(data), sha256=digest(data)),
                'archive member differs: '+name)
    for item in manifest['omitted']:
        safe(item['path'])
        require(item['path'] not in files, 'omission also present as retained file')
    return manifest, files


def verify(archive, output):
    archive, output = archive.resolve(), output.absolute()
    require(not output.exists(), 'refusing existing restoration output')
    manifest, files = unpack(archive)
    run = output/'run'
    run.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        destination = run/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('xb') as stream:
            stream.write(data)
    require(bindings(run) == manifest['binding'], 'restored Linux binding differs')
    reaudit(run)
    result = dict(schema='preinit-linux-restoration-v1', status='passed', files=len(files),
        omitted_files=len(manifest['omitted']), archive_sha256=sha(archive), **manifest['binding'],
        full_boot_archive_and_module_reaudit=True, external_kernel_image_rechecked=False,
        linux_rerun=False, simulation_rerun=False, symlinks_restored=False, source_authenticity_established=False)
    (output/'verification.json').write_bytes(encoded(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    create = sub.add_parser('pack')
    create.add_argument('--run', type=Path, required=True)
    create.add_argument('--archive', type=Path, required=True)
    check = sub.add_parser('verify')
    check.add_argument('--archive', type=Path, required=True)
    check.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = pack(args.run, args.archive) if args.operation == 'pack' else verify(args.archive, args.output)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
