#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore and re-audit observations, explicitly excluding omitted boot binaries."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.application_recovery_paths.verify import verify


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def safe(name):
    path = PurePosixPath(name)
    require(bool(path.parts) and not path.is_absolute() and '..' not in path.parts and
            str(path) == name, 'Unsafe evidence path')
    return path


def restore(summary, output):
    summary = Path(summary)
    record = json.loads(summary.read_text())
    archive = ROOT / safe(record['evidence']['path'])
    require(sha(archive) == record['evidence']['sha256'], 'Archive checksum differs')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    names = set()
    with tarfile.open(archive) as handle:
        for item in handle:
            name = str(safe(item.name))
            require(item.isfile() and name not in names, 'Nonregular or duplicate archive member')
            names.add(name)
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(handle.extractfile(item).read())
    manifest_path = output / 'manifest.json'
    require(sha(manifest_path) == record['evidence']['manifest_sha256'], 'Manifest checksum differs')
    manifest = json.loads(manifest_path.read_text())
    require(names == set(manifest['files']) | {'manifest.json'}, 'Archive inventory differs')
    for name, item in manifest['files'].items():
        path = output / safe(name)
        require(path.stat().st_size == item['bytes'] and sha(path) == item['sha256'],
                'Retained file differs: ' + name)
    for name in ('verify.py', 'audit.py', 'plan.json', 'guest.c', 'bench.py'):
        require(sha(output / 'verification-source/experiments/application_recovery_paths' / name) ==
                sha(Path(__file__).with_name(name)), 'Verifier/source version differs: ' + name)
    require(sha(output / 'verification-source/experiments/stalled_host/audit.py') ==
            sha(ROOT / 'experiments/stalled_host/audit.py'), 'Pin observer version differs')
    report = verify(output / 'attempt-02/run', observations_only=True)
    local = json.loads((output / 'attempt-02/strict-audit.json').read_text())
    differing = {'kernel_bytes_checked', 'guest_and_module_bytes_checked', 'boot_archives_checked', 'verification_scope'}
    require({k:v for k,v in report.items() if k not in differing} ==
            {k:v for k,v in local.items() if k not in differing}, 'Recomputed observation audit differs')
    require(local['kernel_bytes_checked'] and local['guest_and_module_bytes_checked'] and
            local['boot_archives_checked'] == 5, 'Missing prior full local byte verification')
    require(report['status'] == 'passed' and not report['kernel_bytes_checked'] and
            not report['guest_and_module_bytes_checked'] and report['boot_archives_checked'] == 0,
            'Archive scope must not claim omitted byte checks')
    return {'schema': 'application-recovery-restoration-v2', 'status': 'passed',
            'archive_sha256': sha(archive), 'verified_files': len(manifest['files']),
            'observation_audit_identical': True, 'executed_boots': 0,
            'kernel_bytes_checked': False, 'guest_and_module_bytes_checked': False,
            'boot_archives_checked': 0,
            'scope': 'Safe extraction, retained-file hashes and independent observation audit. Omitted kernel, executables and initramfs are not checked or executed.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', type=Path, default=ROOT / 'results/application_recovery_paths_20261028.json')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        report = restore(args.summary, Path(directory) / 'restored')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
