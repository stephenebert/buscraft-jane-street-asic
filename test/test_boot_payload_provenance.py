# SPDX-License-Identifier: Apache-2.0
"""Payload type and complete-stream controls for the additive boot audit."""
import gzip
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys

import pytest

from tools.boot_payload import check, members


def entry(name, data=b'', mode=stat.S_IFREG | 0o755, links=1):
    encoded = name.encode() + b'\0'
    fields = [1, mode, 0, 0, links, 0, len(data), 0, 0, 0, 0, len(encoded), 0]
    prefix = b'070701' + b''.join(f'{f:08x}'.encode() for f in fields) + encoded
    return prefix + b'\0' * (-len(prefix) % 4) + data + b'\0' * (-len(data) % 4)


def archive(*entries):
    return b''.join(entries) + entry('TRAILER!!!', mode=0)


def expected(data=b'program'):
    return {'guest': {'sha256': hashlib.sha256(data).hexdigest(), 'executable': True}}


def test_regular_payload_and_normal_rootfs_links_pass():
    data = archive(entry('.', mode=stat.S_IFDIR | 0o755),
                   entry('bin', mode=stat.S_IFDIR | 0o755),
                   entry('bin/sh', b'busybox', stat.S_IFLNK | 0o777), entry('./guest', b'program'))
    report = check(data + b'\0' * 256, expected())
    assert report['archive_count'] == 1
    assert report['checked'][0]['path'] == 'guest'


def test_complete_nonoverlapping_concatenated_archives_pass():
    data = archive(entry('guest', b'program')) + b'\0' * 8 + archive(entry('other', b'other'))
    assert check(data, expected())['archive_count'] == 2


@pytest.mark.parametrize('mode, message', [(stat.S_IFLNK | 0o777, 'not regular'),
                                           (stat.S_IFREG | 0o644, 'execute permissions')])
def test_same_bytes_wrong_boot_type_or_permissions_fail(mode, message):
    with pytest.raises(ValueError, match=message):
        check(archive(entry('guest', b'program', mode)), expected())


@pytest.mark.parametrize('name', ['guest', './guest', './/guest'])
def test_later_archive_cannot_replace_a_required_member(name):
    data = archive(entry('guest', b'program')) + archive(entry(name, b'other'))
    with pytest.raises(ValueError, match='duplicate canonical'):
        check(data, expected())


def test_duplicate_canonical_paths_in_same_archive_fail():
    with pytest.raises(ValueError, match='duplicate canonical'):
        members(archive(entry('./guest', b'one'), entry('guest', b'two')))


@pytest.mark.parametrize('tail', [b'junk', b'070701', archive(entry('extra'))[:-2]])
def test_trailing_nonpadding_and_partial_second_archives_fail(tail):
    with pytest.raises(ValueError):
        check(archive(entry('guest', b'program')) + tail, expected())


@pytest.mark.parametrize('name', ['/guest', '../guest', 'x/../guest', 'guest\0other', ''])
def test_unsafe_or_ambiguous_names_fail(name):
    with pytest.raises(ValueError):
        members(archive(entry(name, b'program')))


@pytest.mark.parametrize('mode, links', [(stat.S_IFREG | 0o755, 2),
                                        (stat.S_IFCHR | 0o600, 1),
                                        (stat.S_IFSOCK | 0o600, 1),
                                        (0, 1)])
def test_hardlinks_and_unmodeled_types_fail(mode, links):
    with pytest.raises(ValueError):
        members(archive(entry('guest', b'program', mode, links)))


def test_missing_trailer_and_truncated_content_fail():
    for data in (entry('guest', b'program'), entry('guest', b'program')[:-5]):
        with pytest.raises(ValueError):
            members(data)


def test_required_file_under_symlink_ancestor_fails():
    data = archive(entry('bin', b'elsewhere', stat.S_IFLNK | 0o777), entry('bin/guest', b'program'))
    with pytest.raises(ValueError, match='non-directory boot ancestor'):
        check(data, {'bin/guest': expected()['guest']})


def test_cli_retains_pass_and_failure_without_overwriting(tmp_path):
    program = Path(__file__).resolve().parents[1] / 'tools/boot_payload.py'
    manifest = tmp_path / 'expected.json'
    manifest.write_text(json.dumps(expected()))
    for name, data, success in [('good', archive(entry('guest', b'program')), True),
                              ('bad', archive(entry('guest', b'program', stat.S_IFLNK | 0o777)), False)]:
        source, receipt = tmp_path / (name + '.cpio.gz'), tmp_path / (name + '.json')
        source.write_bytes(gzip.compress(data))
        command = [sys.executable, '-B', str(program), '--archive', str(source),
                   '--expected', str(manifest), '--output', str(receipt)]
        completed = subprocess.run(command, capture_output=True, text=True)
        assert completed.returncode == (0 if success else 1), completed.stderr
        assert json.loads(receipt.read_text())['status'] == ('passed' if success else 'failed')
        retained = receipt.read_bytes()
        assert subprocess.run(command, capture_output=True).returncode != 0
        assert receipt.read_bytes() == retained


def test_interpreter_symlink_must_match_expected_target():
    data = archive(entry('bin', mode=stat.S_IFDIR | 0o755),
                   entry('bin/sh', b'busybox', stat.S_IFLNK | 0o777), entry('guest', b'program'))
    manifest = {**expected(), 'bin/sh': {'target': 'busybox'}}
    assert check(data, manifest)['status'] == 'passed'
    manifest['bin/sh']['target'] = 'some-other-interpreter'
    with pytest.raises(ValueError, match='symlink target differs'):
        check(data, manifest)


def test_missing_parent_directory_is_rejected():
    with pytest.raises(ValueError, match='non-directory boot ancestor'):
        check(archive(entry('bin/guest', b'program')), {'bin/guest': expected()['guest']})


@pytest.mark.parametrize('data', [b'\x1f\x8b', b'\x1f\x8b\x08\x00' + b'\0' * 6 + b'\xff' * 20])
def test_malformed_gzip_retains_failed_cli_receipt(tmp_path, data):
    program = Path(__file__).resolve().parents[1] / 'tools/boot_payload.py'
    source, manifest, receipt = (tmp_path / name for name in ('bad.gz', 'expected.json', 'failure.json'))
    source.write_bytes(data)
    manifest.write_text(json.dumps(expected()))
    completed = subprocess.run([sys.executable, '-B', str(program), '--archive', str(source),
                                '--expected', str(manifest), '--output', str(receipt)], capture_output=True)
    assert completed.returncode == 1
    assert json.loads(receipt.read_text())['status'] == 'failed'


def test_parent_directory_must_precede_child():
    data = archive(entry('bin/guest', b'program'), entry('bin', mode=stat.S_IFDIR | 0o755))
    with pytest.raises(ValueError, match='non-directory boot ancestor'):
        check(data, {'bin/guest': expected()['guest']})


def test_unexpected_alias_entry_cannot_replace_a_required_file():
    data = archive(entry('guest', b'program'), entry('alias', b'.', stat.S_IFLNK | 0o777),
                   entry('alias/guest', b'replacement'))
    with pytest.raises(ValueError, match='non-directory boot ancestor'):
        check(data, expected())


@pytest.mark.parametrize('name', ['guest/', 'guest/.'])
@pytest.mark.parametrize('mode', [stat.S_IFREG | 0o755, stat.S_IFLNK | 0o777])
def test_directory_suffix_on_nondirectory_entry_fails(name, mode):
    with pytest.raises(ValueError, match='directory syntax'):
        members(archive(entry(name, b'program', mode)))
