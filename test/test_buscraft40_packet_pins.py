# SPDX-License-Identifier: Apache-2.0
"""Trusted packet pins reject coherently rehashed dependency replacements."""
import copy
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

from tools import check_buscraft40_packet as trusted
from tools import package_buscraft40 as packet

ROOT = Path(__file__).resolve().parents[1]


def manifest(files):
    return dict(schema=packet.SCHEMA, baseline_commit=packet.BASELINE, core_sha256=packet.CORE,
                source_commit='1' * 40, linux_runtime_image=packet.LINUX_IMAGE,
                physical_archive=dict(name=packet.PHYSICAL_NAME, sha256=packet.PHYSICAL_SHA,
                                      manifest_sha256=packet.PHYSICAL_MANIFEST_SHA), files=files)


@pytest.mark.parametrize('name', sorted(trusted.DEPENDENCIES))
def test_every_dependency_pin_rejects_a_coherent_manifest_substitution(name):
    original = manifest({n: dict(type='file', sha256=digest, bytes=1, mode=0o644)
                         for n, digest in trusted.DEPENDENCIES.items()})
    assert trusted.check_dependencies(original) == trusted.DEPENDENCIES
    altered = copy.deepcopy(original)
    altered['files'][name]['sha256'] = '0' * 64
    with pytest.raises(ValueError, match='published dependency identity differs'):
        trusted.check_dependencies(altered)
    del altered['files'][name]
    with pytest.raises(ValueError, match='published dependency identity differs'):
        trusted.check_dependencies(altered)


def write_fixture(tmp_path, payload, label):
    source = tmp_path / (label + '.bin')
    source.write_bytes(payload)
    name = 'dependencies/recovery/fixture/kernel_fixture.ko'
    inventory = packet.Inventory()
    inventory.add(name, source)
    bundle = tmp_path / (label + '.tar.gz')
    packet.write_bundle(bundle, manifest(inventory.files), inventory.blobs)
    return bundle, {name: packet.sha(source)}


@pytest.mark.parametrize('restore', [False, True])
def test_coherently_rehashed_wrong_module_fails_before_delegation_or_restore(tmp_path, restore):
    physical = tmp_path / 'physical.tar.gz'
    physical.write_bytes(b'physical fixture')
    output = tmp_path / 'output' if restore else None
    with patch.object(packet, 'PHYSICAL_SHA', packet.sha(physical)):
        _, pins = write_fixture(tmp_path, b'qualified module', 'original')
        changed, _ = write_fixture(tmp_path, b'changed module', 'changed')
        # The old bundle-integrity verifier accepts the recomputed blob and manifest.
        assert packet.verify_bundle(changed)['files']
        with patch.object(trusted, 'DEPENDENCIES', pins), \
             patch.object(trusted, 'BUNDLE_SHA256', packet.sha(changed)), \
             patch.object(packet, 'verify') as verify, patch.object(packet, 'restore') as extract:
            with pytest.raises(ValueError, match='published dependency identity differs'):
                trusted.check(changed, physical, output)
            verify.assert_not_called()
            extract.assert_not_called()
    assert not (tmp_path / 'output').exists()


def test_expected_packet_delegates_original_full_verification(tmp_path):
    physical = tmp_path / 'physical.tar.gz'
    physical.write_bytes(b'physical fixture')
    with patch.object(packet, 'PHYSICAL_SHA', packet.sha(physical)):
        bundle, pins = write_fixture(tmp_path, b'qualified module', 'original')
        legacy_report = dict(status='passed', bundle_sha256=packet.sha(bundle), physical_sha256=packet.sha(physical))
        with patch.object(trusted, 'DEPENDENCIES', pins), \
             patch.object(trusted, 'BUNDLE_SHA256', packet.sha(bundle)), \
             patch.object(packet, 'verify', return_value=legacy_report) as verify:
            result = trusted.check(bundle, physical)
            verify.assert_called_once_with(bundle, physical)
            assert result['independently_pinned_dependencies'] == pins
            assert result['trusted_release'] == trusted.RELEASE


def test_outer_archive_pin_cannot_be_replaced_by_an_embedded_digest(tmp_path):
    bundle, _ = write_fixture(tmp_path, b'new self-consistent packet', 'changed')
    with patch.object(packet, 'verify') as verify:
        with pytest.raises(ValueError, match='published 40 MHz evidence archive digest differs'):
            trusted.check(bundle, tmp_path / 'unused-physical')
        verify.assert_not_called()


@pytest.mark.parametrize('mode,optimize', [(None, None), ('-O', None), ('-OO', None), (None, '1'), (None, '2')])
def test_dependency_checks_survive_python_optimization(mode, optimize):
    env = os.environ.copy()
    env.pop('PYTHONOPTIMIZE', None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    if optimize is not None:
        env['PYTHONOPTIMIZE'] = optimize
    code = ('from tools.check_buscraft40_packet import check_dependencies; '
            'check_dependencies({"linux_runtime_image": "self-reported-other-runtime", "files": {}})')
    result = subprocess.run([sys.executable, '-B', *([mode] if mode else []), '-c', code],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert 'published Linux runtime identity differs' in result.stderr
