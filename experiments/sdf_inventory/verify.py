#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore original SDF inputs and verify the corrected structural audit."""
import argparse
import io
import json
from pathlib import Path, PurePosixPath
import tarfile
import sys
from audit import require, sha
from run import audit
from regressions import reproduce_original

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from tools.evidence_source_policy import POLICY_PATH, compare_source, validate_policy
AUDITOR_SOURCES = ('audit.py', 'run.py', 'verify.py', 'regressions.py', 'package_followup.py', 'README.md')


def safe_members(archive):
    members, seen = [], set()
    for member in archive.getmembers():
        path = PurePosixPath(member.name)
        require(member.isfile() and not path.is_absolute() and '..' not in path.parts
                and str(path) == member.name and member.name not in seen,
                'unsafe or duplicate archive member: ' + member.name)
        seen.add(member.name)
        members.append(member)
    require(bool(members), 'empty archive')
    return members


def safety_controls():
    outcomes = []
    for label, name, kind in [('traversal', '../outside', tarfile.REGTYPE),
                              ('absolute', '/outside', tarfile.REGTYPE),
                              ('symlink', 'link', tarfile.SYMTYPE),
                              ('hardlink', 'link', tarfile.LNKTYPE),
                              ('duplicate', 'same', tarfile.REGTYPE)]:
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w') as archive:
            info = tarfile.TarInfo(name); info.type = kind
            archive.addfile(info)
            if label == 'duplicate': archive.addfile(info)
        data.seek(0)
        with tarfile.open(fileobj=data) as archive:
            try: safe_members(archive)
            except ValueError: outcomes.append({'case': label, 'status': 'rejected_as_expected'})
            else: raise ValueError('unsafe archive control accepted: ' + label)
    return outcomes


def restore(index, output):
    archive_path = REPO / index['archive']['path']
    archive_bytes = archive_path.read_bytes()
    require(len(archive_bytes) == index['archive']['bytes']
            and sha(archive_bytes) == index['archive']['sha256'], 'archive hash/size differs')
    require(not output.exists() and not output.is_symlink(), 'output already exists')
    with tarfile.open(archive_path, 'r:gz') as archive:
        members = safe_members(archive)
        require({member.name for member in members} == set(index['files']), 'archive manifest differs')
        # Check every member before creating output; never use extractall.
        for member in members:
            expected = index['files'][member.name]
            data = archive.extractfile(member).read()
            require(member.size == expected['bytes'] and sha(data) == expected['sha256'], 'member bytes differ: ' + member.name)
        output.mkdir(parents=True, exist_ok=False)
        for member in members:
            target = output / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as stream:
                stream.write(archive.extractfile(member).read())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New directory; existing paths are refused.')
    args = parser.parse_args()
    require(not args.output.exists() and not args.output.is_symlink(), 'output already exists')
    policy = validate_policy(REPO)
    source_changes = []
    followup = json.loads((REPO / 'results/sdf_inventory_followup.json').read_bytes())
    require(followup['schema'] == 'sdf-inventory-checker-followup-v1'
            and followup['auditor_sources'] == list(AUDITOR_SOURCES), 'follow-up source manifest differs')
    original_bytes = (REPO / 'results/sdf_inventory.json').read_bytes()
    require(sha(original_bytes) == followup['original_index']['sha256'], 'original index differs')
    original = json.loads(original_bytes)
    require(original['archive'] == followup['original_archive'], 'original archive identity differs')
    controls = safety_controls()
    correction = args.output / 'correction'
    raw = args.output / 'original'
    restore(followup, correction)
    require((correction / 'original-index.json').read_bytes() == original_bytes,
            'captured original index differs')
    for name in followup['auditor_sources']:
        change = compare_source(REPO, 'experiments/sdf_inventory/' + name,
                                sha((correction / 'auditor' / name).read_bytes()), policy)
        if change is not None:
            source_changes.append(change)
    restore(original, raw)
    for captured, current in [('inputs/physical_qualification.json', 'results/pin_routing_evidence/physical_qualification.json'),
                               ('inputs/hosted_flex_v3.json', 'results/hosted_flex_v3.json')]:
        require((raw / captured).read_bytes() == (REPO / current).read_bytes(), 'qualification receipt differs: ' + current)
    reproduction = reproduce_original(raw)
    require(reproduction == json.loads((correction / 'original-defect.json').read_bytes()),
            'original defect reproduction differs')
    report = audit(raw)
    require(report == json.loads((correction / 'report.json').read_bytes()), 'corrected report differs')
    require(report['netlist_sha256'] == original['netlist_sha256'] == followup['netlist_sha256'],
            'index netlist differs')
    previous = json.loads((raw / 'report.json').read_bytes())
    require(report['inventories'] == previous['inventories'], 'unchanged export inventory differs from original observation')
    result = {'status': 'passed_with_documented_limits',
              'original_archive_sha256': original['archive']['sha256'],
              'followup_archive_sha256': followup['archive']['sha256'],
              'checked_files': len(original['files']) + len(followup['files']),
              'inventory_cases': len(report['inventories']),
              'sdf_rejection_controls': len(report['negative_controls']) + len(report['traversal_regression_controls']),
              'archive_rejection_controls': controls,
              'historical_incorrect_acceptances_reproduced': sum(c['status'] == 'incorrectly_accepted' for c in reproduction['cases']),
              'report_sha256': sha((correction / 'report.json').read_bytes()),
              'limits': report['limits'],
              'source_policy_sha256': sha((REPO / POLICY_PATH).read_bytes()),
              'documentation_drift': [item for item in source_changes if item['kind'] == 'documentation'],
              'approved_source_updates': [item for item in source_changes if item['kind'] == 'approved_wrapper_update']}
    (args.output / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    (args.output / 'verification.json').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
