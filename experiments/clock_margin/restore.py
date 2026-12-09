#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore both timing packets and audit saved observations; never run STA."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):
        raise ValueError('Python optimization is forbidden: saved evidence checks require assertions')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    summary = json.loads((ROOT/'results/clock_margin.json').read_text())
    archive = ROOT/summary['evidence']['path']
    assert sha(archive) == summary['evidence']['sha256']
    assert archive.stat().st_size == summary['evidence']['bytes']
    old = json.loads((ROOT/'results/clock_envelope.json').read_text())
    assert old['evidence']['sha256'] == summary['audit']['reference_archive_sha256']
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    reference = out/'reference'
    command = [sys.executable, '-B', str(ROOT/'experiments/clock_envelope/restore.py'), '--output', str(reference)]
    proc = subprocess.run(command, capture_output=True, text=True)
    (out/'reference-restore.log').write_text(proc.stdout+proc.stderr)
    assert proc.returncode == 0, 'Original timing archive failed its audit'
    packet = out/'evidence'
    packet.mkdir()
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        names = [m.name for m in members]
        assert len(names) == len(set(names))
        for member in members:
            name = PurePosixPath(member.name)
            assert member.isfile() and not name.is_absolute() and '..' not in name.parts
            target = packet/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())
    inventory = packet/'inventory.json'
    assert sha(inventory) == summary['evidence']['inventory_sha256']
    entries = json.loads(inventory.read_text())
    assert set(names) == set(entries) | {'inventory.json'}
    for name, item in entries.items():
        path = packet/name
        assert sha(path) == item['sha256'] and path.stat().st_size == item['bytes'], name
    command = [sys.executable, '-B', str(packet/'package-source/experiments/clock_margin/audit.py'),
               str(packet), '--reference', str(reference/'evidence'), '--output', str(out/'audit.json')]
    proc = subprocess.run(command, capture_output=True, text=True)
    (out/'audit.log').write_text(proc.stdout+proc.stderr)
    assert proc.returncode == 0, 'Saved-observation audit failed'
    assert json.loads((out/'audit.json').read_text()) == summary['audit']
    receipt = {'schema': 'clock-margin-restoration-v1', 'status': 'passed',
               'archive_sha256': sha(archive), 'reference_archive_sha256': old['evidence']['sha256'],
               'new_packet_files_checked': len(entries), 'new_sta_observations_audited': 6,
               'prior_sta_observations_rechecked': 6, 'solver_executed': False,
               'scope': 'Archived identities, constraints, predictions and saved STA observations only'}
    (out/'verification.json').write_text(json.dumps(receipt, indent=2, sort_keys=True)+'\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
