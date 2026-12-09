#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore saved observations and report integrity and engineering acceptance separately."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile

from audit import audit, exit_code
from binding import verify_binding
from derive import sha
from run import check

ROOT = Path(__file__).resolve().parents[2]
FOLLOWUP = 'results/io_timing_envelope_followup.json'
sys.path.insert(0, str(ROOT))
from tools.evidence_source_policy import POLICY_PATH, compare_source, validate_policy


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def extract(root, descriptor, output):
    archive = root / descriptor['path']
    check(sha(archive) == descriptor['sha256'] and archive.stat().st_size == descriptor['bytes'],
          'Archive identity mismatch: ' + descriptor['path'])
    output.mkdir()
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        names = [m.name for m in members]
        check(len(names) == len(set(names)), 'Duplicate archive path')
        for member in members:
            name = PurePosixPath(member.name)
            check(member.isfile() and not name.is_absolute() and '..' not in name.parts,
                  'Unsafe archive entry')
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())
    inventory = output / 'inventory.json'
    check(sha(inventory) == descriptor['inventory_sha256'], 'Inventory mismatch')
    entries = json.loads(inventory.read_text())
    check(set(names) == set(entries) | {'inventory.json'}, 'Archive inventory differs')
    for name, item in entries.items():
        path = output / name
        check(sha(path) == item['sha256'] and path.stat().st_size == item['bytes'],
              'Archived file differs: ' + name)
    return entries


def historical_observations(result):
    """Only these fields changed when the verdict was made explicit."""
    return {key: value for key, value in result.items()
            if key not in ('schema', 'audit_sha256', 'integrity_status', 'engineering_verdict')}


def restore(output, root=ROOT, verify_followup=True):
    check(__debug__ and not os.environ.get('PYTHONOPTIMIZE'),
          'Optimization forbidden while restoring original reference evidence')
    root, output = Path(root).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    summary = json.loads((root / 'results/io_timing_envelope.json').read_text())
    followup = None
    source_changes = []
    policy = validate_policy(root)
    if verify_followup:
        followup = json.loads((root / FOLLOWUP).read_text())
        entries = extract(root, followup['evidence'], output / 'followup')
        for name, item in entries.items():
            if name.startswith('source/'):
                change = compare_source(root, name.removeprefix('source/'), item['sha256'], policy)
                if change is not None:
                    source_changes.append(change)
        check(followup['original_evidence'] == summary['evidence'], 'Historical archive binding changed')
        check(sha(root / 'results/io_timing_envelope.json') == followup['original_summary_sha256'],
              'Historical summary binding changed')
    reference = json.loads((root / 'results/clock_envelope.json').read_text())
    check(reference['evidence']['sha256'] == summary['required_reference_evidence']['sha256'],
          'Reference archive identity mismatch')
    process = subprocess.run([sys.executable, '-B', str(root / 'experiments/clock_envelope/restore.py'),
                              '--output', str(output / 'reference')], capture_output=True, text=True, timeout=120)
    (output / 'reference-restore.log').write_text(process.stdout + process.stderr)
    check(process.returncode == 0, 'Reference restoration failed; see reference-restore.log')
    packet = output / 'evidence'
    entries = extract(root, summary['evidence'], packet)
    result = audit(packet, output / 'reference/evidence')
    save(output / 'audit.json', result)
    check(historical_observations(result) == historical_observations(summary['audit']),
          'Corrected audit changes the historical observations')
    plan = json.loads((packet / 'source/experiments/io_timing_envelope/plan.json').read_text())
    binding = verify_binding(root, plan, output / 'reference/evidence')
    save(output / 'source-binding.json', binding)
    if followup is not None:
        check(result == followup['audit'], 'Re-audit differs from the follow-up record')
        check(binding == followup['source_binding'], 'Source binding differs from the follow-up record')
    receipt = {'schema': 'io-timing-envelope-restoration-v2',
               'integrity_status': 'verified', 'engineering_verdict': result['engineering_verdict'],
               'archive_sha256': summary['evidence']['sha256'],
               'reference_archive_sha256': reference['evidence']['sha256'],
               'packet_files_checked': len(entries), 'sta_observations_audited': result['sta_jobs'],
               'source_binding_sha256': sha(output / 'source-binding.json'),
               'audit_sha256': sha(output / 'audit.json'), 'solver_executed': False,
               'scope': 'Saved observation audit and current qualified source binding; no new timing run.',
               'source_policy_sha256': sha(root / POLICY_PATH),
               'documentation_drift': [item for item in source_changes if item['kind'] == 'documentation'],
               'approved_source_updates': [item for item in source_changes if item['kind'] == 'approved_wrapper_update']}
    save(output / 'verification.json', receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--integrity-only', action='store_true',
                        help='Allow an engineering rejection to return zero; the verdict stays visible.')
    args = parser.parse_args()
    existed = args.output.exists()
    try:
        receipt = restore(args.output)
        code = exit_code(receipt, args.integrity_only)
    except (ValueError, KeyError, OSError) as exc:
        receipt = {'schema': 'io-timing-envelope-restoration-v2', 'integrity_status': 'failed',
                   'engineering_verdict': {'status': 'not_evaluated'}, 'error': str(exc),
                   'solver_executed': False}
        # A failed restoration retains all files already written for inspection.
        if not existed and args.output.is_dir():
            save(args.output / 'failure.json', receipt)
        code = 1
    print(json.dumps(receipt, indent=2))
    return code


if __name__ == '__main__':
    sys.exit(main())
