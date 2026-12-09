#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore and audit saved timing evidence; does not execute OpenSTA."""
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
    summary = json.loads((ROOT / 'results/clock_envelope.json').read_text())
    archive = ROOT / summary['evidence']['path']
    assert sha(archive) == summary['evidence']['sha256']
    assert archive.stat().st_size == summary['evidence']['bytes']
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    evidence = out / 'evidence'
    evidence.mkdir()
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        names = [m.name for m in members]
        assert len(set(names)) == len(names)
        for m in members:
            path = PurePosixPath(m.name)
            assert m.isfile() and not path.is_absolute() and '..' not in path.parts
            target = evidence / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(m).read())
    inventory_path = evidence / 'inventory.json'
    assert sha(inventory_path) == summary['evidence']['inventory_sha256']
    inventory = json.loads(inventory_path.read_text())
    assert set(names) == set(inventory) | {'inventory.json'}
    for name, item in inventory.items():
        file = evidence / name
        assert sha(file) == item['sha256'] and file.stat().st_size == item['bytes'], name
    command = [sys.executable, '-B', str(evidence / 'supplement-source/experiments/clock_envelope/summarize.py'),
               str(evidence), '--output', str(out / 'audit.json')]
    proc = subprocess.run(command, capture_output=True, text=True)
    (out / 'audit.log').write_text(proc.stdout + proc.stderr)
    assert proc.returncode == 0, 'Saved-evidence audit failed; see audit.log'
    audit = json.loads((out / 'audit.json').read_text())
    assert audit == summary['audit']
    receipt = {'schema': 'clock-envelope-restoration-v1', 'status': 'passed',
               'archive_sha256': sha(archive), 'files_checked': len(inventory),
               'baseline_reproduced_in_saved_run': audit['baseline_reproduced'],
               'candidate_20ns_closed_in_saved_run': audit['candidate_20ns_closed'],
               'solver_executed': False, 'scope': 'Archive identities and recorded STA observations only'}
    (out / 'verification.json').write_text(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
