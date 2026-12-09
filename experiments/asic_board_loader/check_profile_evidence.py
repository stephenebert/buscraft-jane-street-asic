#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore profile-selection evidence and audit saved public-pin observations."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_saved(packet, work):
    """Run the saved independent decoders, without a simulator or board."""
    if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):
        raise ValueError('Python optimization is forbidden: saved evidence checks require assertions')
    report = json.loads((packet / 'startup/report.json').read_text())
    assert report['status'] == 'passed' and len(report['cases']) == 14
    assert all(case['status'] == 'passed' for case in report['cases'])
    for name, digest in report['source_sha256'].items():
        assert sha(packet / 'source/demo/asic-startup' / name) == digest
    for name, digest in report['artifact_sha256'].items():
        assert sha(packet / 'startup' / name) == digest
    unit = json.loads((packet / 'offline-test.json').read_text())
    assert unit['exit_code'] == 0 and unit['tests'] == 2
    assert sha(packet / 'offline-test.log') == unit['log_sha256']
    assert 'Ran 2 tests' in (packet / 'offline-test.log').read_text()
    assert '\nOK\n' in (packet / 'offline-test.log').read_text()
    for name, digest in unit['source_sha256'].items():
        assert sha(packet / 'source' / name) == digest
    runs = json.loads((packet / 'rtl/runs.json').read_text())
    expected = {'asic_board_loader-flex-v3-e0', 'asic_board_loader-flex-v3-e1',
                'asic_board_loader-legacy-v1-e0', 'continuous_board-flex-v3-e0',
                'continuous_board-flex-v3-e1'}
    assert {run['name'] for run in runs} == expected and len(runs) == 5
    audited = {}
    for run in runs:
        assert run['exit_code'] == 0
        folder = packet / 'rtl' / run['name']
        execution = json.loads((folder / 'execution.json').read_text())
        assert execution['status'] == 'passed' and execution['exit'] == 0 and execution['sources_unchanged']
        tests = list(ET.parse(folder / 'results.xml').iter('testcase'))
        assert len(tests) == 1 and all(tests[0].find(kind) is None for kind in ('error', 'failure', 'skipped'))
        module, function = ('experiments.continuous_board.audit', 'check') if run['name'].startswith('continuous_') else ('experiments.asic_board_loader.audit', 'audit')
        script = f'from pathlib import Path; import json; from {module} import {function}; print(json.dumps({function}(Path({str(folder)!r})), sort_keys=True))'
        command = [sys.executable, '-B', '-c', script]
        result = subprocess.run(command, cwd=folder / 'source',
                                env=dict(os.environ, PYTHONPATH=str(folder / 'source')),
                                capture_output=True, text=True, timeout=60)
        (work / (run['name'] + '-audit.log')).write_text(result.stdout + result.stderr)
        assert result.returncode == 0, run['name']
        audited[run['name']] = json.loads(result.stdout)
        assert audited[run['name']]['status'] == 'passed'
    return {'startup_api_witnesses': 14, 'offline_test_methods': 2,
            'profile_refusals_before_io': 16, 'explicit_profile_startups': 3,
            'rtl_cases': 5, 'saved_pin_audits': audited}


def main():
    if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):
        raise ValueError('Python optimization is forbidden: saved evidence checks require assertions')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    summary = json.loads((ROOT / 'results/board_profile_selection.json').read_text())
    archive = ROOT / summary['evidence']['path']
    assert sha(archive) == summary['evidence']['sha256']
    assert archive.stat().st_size == summary['evidence']['bytes']
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    packet = out / 'evidence'
    packet.mkdir()
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        names = [member.name for member in members]
        assert len(set(names)) == len(names)
        for member in members:
            path = PurePosixPath(member.name)
            assert member.isfile() and not path.is_absolute() and '..' not in path.parts
            target = packet / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())
    assert sha(packet / 'inventory.json') == summary['evidence']['inventory_sha256']
    inventory = json.loads((packet / 'inventory.json').read_text())
    assert set(names) == set(inventory) | {'inventory.json'}
    for name, item in inventory.items():
        file = packet / name
        assert sha(file) == item['sha256'] and file.stat().st_size == item['bytes'], name
    checks = check_saved(packet, out)
    assert checks == summary['checks']
    receipt = {'schema': 'board-profile-selection-restoration-v1', 'status': 'passed',
               'archive_sha256': sha(archive), 'files_checked': len(inventory),
               'rtl_pin_audits_passed': 5, 'simulator_executed': False,
               'physical_board_accessed': False,
               'scope': 'Saved-source identities, saved test outcomes and independent public-pin decoders'}
    (out / 'verification.json').write_text(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
