#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit actual initramfs payloads without unpacking or executing them.

Accept the regular files, directories and symlinks emitted by our newc builder.
Read every concatenated archive. Reject repeated canonical paths, hard links,
unsupported member types and non-padding trailing data rather than guessing
which Linux unpacking effect should establish an executable's identity.
Historical evidence checkers remain unchanged; this is an additive check.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import zlib


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def member_name(name):
    require(isinstance(name, str) and name and '\0' not in name and not name.startswith('/') and
            '\\' not in name and '..' not in name.split('/'), 'unsafe boot member path')
    return str(PurePosixPath(name))


def members(data):
    """Return metadata and bytes for all members of a complete newc stream."""
    result, offset, archives, in_archive = {}, 0, 0, False
    while offset < len(data):
        if not in_archive:
            while offset < len(data) and data[offset] == 0:
                offset += 1
            if offset == len(data):
                break
        require(offset % 4 == 0, 'unaligned boot archive')
        require(offset + 110 <= len(data), 'truncated boot header')
        header = data[offset:offset+110]
        require(header[:6] == b'070701', 'unsupported boot archive or trailing bytes')
        require(re.fullmatch(rb'[0-9a-fA-F]{104}', header[6:]) is not None, 'invalid boot header')
        fields = [int(header[6+i*8:14+i*8], 16) for i in range(13)]
        mode, links, size, namesize = fields[1], fields[4], fields[6], fields[11]
        require(fields[12] == 0, 'nonzero newc checksum field')
        offset += 110
        require(namesize >= 2 and offset + namesize <= len(data), 'invalid boot member name length')
        raw_name = data[offset:offset+namesize]
        require(raw_name[-1:] == b'\0' and b'\0' not in raw_name[:-1], 'invalid boot member name')
        try:
            name = member_name(raw_name[:-1].decode('utf-8'))
        except UnicodeDecodeError as error:
            raise ValueError('non-UTF-8 boot member name') from error
        name_end = offset + namesize
        offset = (name_end + 3) & ~3
        require(offset <= len(data) and not any(data[name_end:offset]), 'invalid name padding')
        end = offset + size
        require(end <= len(data), 'truncated boot content')
        content = data[offset:end]
        offset = (end + 3) & ~3
        require(offset <= len(data) and not any(data[end:offset]), 'invalid content padding')
        if name == 'TRAILER!!!':
            require(raw_name == b'TRAILER!!!\0', 'noncanonical boot trailer')
            require(size == 0, 'boot trailer has content')
            archives += 1
            in_archive = False
            continue
        in_archive = True
        require(name not in result, 'duplicate canonical boot member: ' + name)
        kind = stat.S_IFMT(mode)
        require(kind in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK), 'unsupported boot member type: ' + name)
        require(name != '.' or kind == stat.S_IFDIR, 'boot root is not a directory')
        # Linux unpacks in record order. An earlier symlink must not redirect
        # any later entry, even one outside the expected-file manifest.
        for parent in PurePosixPath(name).parents:
            if str(parent) != '.':
                require(str(parent) in result and stat.S_ISDIR(result[str(parent)]['mode']),
                        'non-directory boot ancestor: ' + str(parent))
        if kind != stat.S_IFDIR:
            require(not raw_name[:-1].endswith((b'/', b'/.')),
                    'directory syntax on non-directory boot member: ' + name)
        if kind == stat.S_IFREG:
            require(links == 1, 'hard-linked boot file is unsupported: ' + name)
        elif kind == stat.S_IFDIR:
            require(size == 0, 'boot directory has content: ' + name)
        else:
            require(size > 0 and b'\0' not in content, 'invalid boot symlink target: ' + name)
        result[name] = dict(mode=mode, data=content)
    require(not in_archive and archives > 0, 'boot archive has no closing trailer')
    return result, archives


def check(data, expected):
    """Check required regular files against SHA256 and optional exact modes.

    Expected JSON maps regular paths to {sha256, executable?, mode?}, and
    symlinks to {target, mode?}. Hashes should come from the experiment's frozen
    binary manifest; include its init script and interpreter symlink too.
    Executable means at least one execute bit. Mode is the full numeric st_mode.
    """
    require(isinstance(expected, dict) and expected, 'empty expected boot manifest')
    payload, count = members(data)
    checked = []
    for path, specification in expected.items():
        require(member_name(path) == path, 'expected path is not canonical: ' + path)
        require(isinstance(specification, dict), 'invalid expected file specification: ' + path)
        require(path in payload, 'missing required boot file: ' + path)
        item = payload[path]
        for parent in PurePosixPath(path).parents:
            if str(parent) != '.':
                require(str(parent) in payload and stat.S_ISDIR(payload[str(parent)]['mode']),
                        'non-directory boot ancestor: ' + str(parent))
        if 'target' in specification:
            require(set(specification) <= {'target', 'mode'} and isinstance(specification['target'], str),
                    'invalid expected symlink specification: ' + path)
            require(stat.S_ISLNK(item['mode']), 'required boot symlink has wrong type: ' + path)
            require(item['data'] == specification['target'].encode('utf-8'), 'boot symlink target differs: ' + path)
        else:
            require(set(specification) <= {'sha256', 'executable', 'mode'} and
                    isinstance(specification.get('sha256'), str) and
                    re.fullmatch(r'[0-9a-f]{64}', specification.get('sha256', '')) is not None,
                    'invalid expected file specification: ' + path)
            require(stat.S_ISREG(item['mode']), 'required boot file is not regular: ' + path)
            require(digest(item['data']) == specification['sha256'], 'boot file bytes differ: ' + path)
            if 'executable' in specification:
                require(type(specification['executable']) is bool, 'invalid executable requirement')
                require(bool(item['mode'] & 0o111) == specification['executable'], 'boot execute permissions differ: ' + path)
        if 'mode' in specification:
            require(type(specification['mode']) is int and item['mode'] == specification['mode'],
                    'boot file mode differs: ' + path)
        checked.append(dict(path=path, sha256=digest(item['data']), mode=item['mode']))
    return dict(schema='boot-payload-audit-v1', status='passed', archive_count=count,
                members=len(payload), checked=checked,
                scope='Archive bytes, member types, paths and required payloads only; no new Linux boot or physical qualification.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', required=True, type=Path, help='newc or gzip-compressed newc file')
    parser.add_argument('--expected', required=True, type=Path, help='expected file manifest JSON')
    parser.add_argument('--output', required=True, type=Path, help='new receipt path')
    args = parser.parse_args()
    require(not args.output.exists(), 'preserve the existing boot audit receipt')
    packed = args.archive.read_bytes()
    try:
        raw = gzip.decompress(packed) if packed.startswith(b'\x1f\x8b') else packed
        result = check(raw, json.loads(args.expected.read_text()))
    except (ValueError, OSError, EOFError, zlib.error) as error:
        result = dict(schema='boot-payload-audit-v1', status='failed', error=str(error))
    result.update(archive_sha256=digest(packed), expected_sha256=digest(args.expected.read_bytes()),
                  auditor_sha256=digest(Path(__file__).read_bytes()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as handle:
        handle.write(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps(result, sort_keys=True))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
