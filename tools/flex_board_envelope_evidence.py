#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore and re-audit the flex-v3 board-delay supplement without a simulator."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def load(path):
    return json.loads(path.read_text())


def relative(name):
    path = PurePosixPath(name)
    require(name and not path.is_absolute() and '..' not in path.parts
            and '\\' not in name and str(path) == name,
            'Invalid evidence path: ' + repr(name))
    return path


def execute(command, directory, name):
    with (directory / (name + '.log')).open('x') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
    require(result.returncode == 0, 'Re-audit failed; see ' + name + '.log')


def verify(summary_path, output):
    summary = load(summary_path)
    require(summary['schema'] == 'flex-board-envelope-evidence-v1', 'Unexpected summary schema')
    evidence = summary['evidence']
    archive = ROOT / relative(evidence['archive'])
    require(archive.stat().st_size == evidence['bytes'] and
            digest(archive) == evidence['sha256'], 'Archive identity differs')
    retained = output / 'retained'
    retained.mkdir()
    with tarfile.open(archive, 'r:gz') as bundle:
        members = bundle.getmembers()
        names = [member.name for member in members]
        require(len(set(names)) == len(names), 'Duplicate archive member')
        for member in members:
            relative(member.name)
            require(member.isfile(), 'Non-file archive member: ' + member.name)
            destination = retained / member.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as source, destination.open('xb') as target:
                shutil.copyfileobj(source, target)
    inventory_path = retained / 'inventory.json'
    require(digest(inventory_path) == evidence['inventory_sha256'], 'Inventory differs')
    inventory = load(inventory_path)
    require(set(inventory) | {'inventory.json'} == set(names), 'Archive inventory differs')
    require(len(inventory) == evidence['files'], 'Evidence file count differs')
    for name, identity in inventory.items():
        path = retained / relative(name)
        require(path.stat().st_size == identity['bytes'] and
                digest(path) == identity['sha256'], 'Retained file differs: ' + name)

    # The audit uses the execution snapshot, plus its explicitly separate review
    # supplement. It does not import the current checkout's changing helpers.
    run = retained / 'run'
    workspace = output / 'audit-source'
    shutil.copytree(run / 'source', workspace)
    supplement = load(retained / 'auditor-source.json')
    for name, expected in supplement.items():
        source = retained / 'auditor-source' / relative(name)
        require(digest(source) == expected, 'Auditor supplement differs: ' + name)
        destination = workspace / name
        require(not destination.exists(), 'Supplement overwrites an execution source: ' + name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    observer = workspace / 'experiments/flex_board_envelope/audit_v2.py'
    original_report = load(run / 'audit-v2.json')
    (run / 'audit-v2.json').rename(run / 'retained-audit-v2.json')
    execute([sys.executable, '-B', str(observer), str(run)], output, 'observations')
    checked = load(run / 'audit-v2.json')
    require(checked == original_report, 'Regenerated observation report differs')
    require(checked['passed'] and checked['main_counts'] ==
            {'total': 72, 'accepted': 48, 'electrically_rejected': 24},
            'Observed matrix differs')
    require(len(checked['rtl_routed_comparisons']) == 72 and
            all(row['exact_public_rows'] for row in checked['rtl_routed_comparisons']),
            'RTL/routed replay differs')
    require(len(checked['uart_reference_comparisons']) == 72 and
            all(row['exact_latch_oe_edges'] and row['exact_origin_start_and_end']
                for row in checked['uart_reference_comparisons']),
            'UART reference comparison differs')

    # Preserve the original controls, then regenerate them against the restored
    # observations. Rejection must come from the observer, not archive hashing.
    controls = run / 'audit-controls'
    expected_controls = load(controls / 'results.json')
    controls.rename(run / 'retained-audit-controls')
    execute([sys.executable, '-B',
             str(workspace / 'experiments/flex_board_envelope/test_audit.py'),
             str(run)], output, 'observer-controls')
    repeated_controls = load(controls / 'results.json')
    require(repeated_controls == expected_controls and repeated_controls['passed'],
            'Observer controls differ')
    require(len(repeated_controls['controls']) == 9 and
            all(row['rejected'] for row in repeated_controls['controls']),
            'Incomplete observer controls')

    deployment = retained / 'deployment'
    execute([sys.executable, '-B', str(deployment / 'validate.py'),
             '--source', str(deployment / 'source'),
             '--output', str(output / 'deployment-check')], output, 'deployment')
    deployment_result = load(output / 'deployment-check/result.json')
    require(deployment_result['status'] == 'passed' and
            deployment_result['new_routes_conflict_free'] and
            deployment_result['missing_routing_helper_detected'],
            'Deployment check failed')
    return dict(schema='flex-board-envelope-restoration-v1', status='passed',
                archive_sha256=evidence['sha256'], files_verified=len(inventory),
                main_histories=72, uart_references=72,
                main_counts=checked['main_counts'],
                rtl_routed_pairs=72, uart_reference_pairs=72,
                observer_controls=9,
                deployment='isolated CPython preflight and source-derived ownership',
                simulator_executed=False, physical_hardware_tested=False,
                scope='Integrity and re-audit of retained observations; no new chip simulation or physical qualification.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', type=Path,
                        default=ROOT / 'results/flex_board_envelope.json')
    parser.add_argument('--output', type=Path, help='Fresh directory for restored evidence and logs')
    args = parser.parse_args()
    if args.output:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=False)
        result = verify(args.summary.resolve(), output)
        (output / 'verification.json').write_text(json.dumps(result, indent=2) + '\n')
    else:
        with tempfile.TemporaryDirectory(prefix='flex-board-envelope-') as temporary:
            result = verify(args.summary.resolve(), Path(temporary))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
