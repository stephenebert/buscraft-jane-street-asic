#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check stored migration receipts byte-for-byte without rerunning simulations.

This is an archive-integrity check. Functional acceptance remains in each
experiment's independent auditor; hashes are not signatures or silicon proof.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def contained(root, name):
    path = root / name
    require(not Path(name).is_absolute() and '..' not in Path(name).parts and
            path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()),
            'Missing or escaping receipt: ' + name)
    return path


def verify_manifest(root, manifest):
    files = manifest['files']
    require(bool(files), 'Empty receipt inventory')
    seen, members = set(), 0
    for item in files:
        name = item.get('stored_path', item.get('path'))
        require(name not in seen, 'Duplicate receipt: ' + name)
        seen.add(name)
        path = contained(root, name)
        data = path.read_bytes()
        require(digest(data) == item.get('stored_sha256', item.get('sha256')) and
                len(data) == item.get('stored_bytes', item.get('bytes')), 'Receipt changed: ' + name)
        if item.get('encoding') == 'gzip':
            raw = gzip.decompress(data)
            require(digest(raw) == item['source_sha256'] and len(raw) == item['source_bytes'],
                    'Decompressed receipt changed: ' + name)
        if 'archive_members' in item:
            expected = {record['path']: record for record in item['archive_members']}
            require(len(expected) == len(item['archive_members']), 'Duplicate archive member')
            with tarfile.open(path, 'r:gz') as archive:
                actual = archive.getmembers()
                require(len(actual) == len(expected) and {m.name for m in actual} == set(expected),
                        'Archive inventory differs: ' + name)
                for member in actual:
                    require(member.isfile() and not Path(member.name).is_absolute() and
                            '..' not in Path(member.name).parts, 'Unsafe archive member')
                    raw = archive.extractfile(member).read()
                    record = expected[member.name]
                    require(digest(raw) == record['sha256'] and len(raw) == record['bytes'],
                            'Archive member changed: ' + member.name)
                members += len(actual)
    if 'summary' in manifest:
        require(digest(contained(root, manifest['summary']).read_bytes()) == manifest['summary_sha256'],
                'Manifest summary changed')
    return dict(files=len(files), archive_members=members)


def verify(root=ROOT):
    summary = json.loads(contained(root, 'results/flexibility_migration.json').read_text())
    require(summary['status'] == 'passed' and summary['hardware_profile'] == 'flex-v2',
            'Migration summary is not passed for flex-v2')
    required = {'board', 'linux', 'timing', 'reviewer'}
    require(set(summary['components']) == required, 'Missing migration component')
    counts = {}
    for name, component in summary['components'].items():
        for record in (component['summary'], component['manifest']):
            require(digest(contained(root, record['path']).read_bytes()) == record['sha256'],
                    'Component binding changed: ' + name)
        manifest = json.loads(contained(root, component['manifest']['path']).read_text())
        counts[name] = verify_manifest(root, manifest)
    for name, checksum in summary['qualified_rtl_sha256'].items():
        require(digest(contained(root, name).read_bytes()) == checksum, 'Qualified RTL changed: ' + name)
    return dict(status='passed', components=counts, rtl_files=len(summary['qualified_rtl_sha256']),
                scope='Stored byte identities verified; no simulation or physical flow rerun.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(verify(args.root.resolve()), indent=2))
