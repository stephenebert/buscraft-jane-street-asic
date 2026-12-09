#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Seal the corrected audit as a small supplement to the original input archive."""
import argparse
import gzip
import json
from pathlib import Path
import shutil
import tarfile

from audit import require, sha

REPO = Path(__file__).resolve().parents[2]
SOURCES = ('audit.py', 'run.py', 'verify.py', 'regressions.py', 'package_followup.py', 'README.md')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, required=True)
    args = parser.parse_args()
    report = json.loads((args.capture / 'report.json').read_bytes())
    reproduction = json.loads((args.capture / 'original-defect.json').read_bytes())
    require(report['schema'] == 'sdf-structural-inventory-v2'
            and report['status'] == 'passed_with_documented_limits', 'missing corrected pass')
    require(reproduction['status'] == 'defect_reproduced', 'missing original defect reproduction')
    original_bytes = (REPO / 'results/sdf_inventory.json').read_bytes()
    original = json.loads(original_bytes)
    require(sha((REPO / original['archive']['path']).read_bytes()) == original['archive']['sha256'],
            'original archive differs')
    packet = args.capture / 'packet'
    packet.mkdir(exist_ok=False)
    (packet / 'auditor').mkdir()
    for name in SOURCES:
        shutil.copyfile(Path(__file__).parent / name, packet / 'auditor' / name)
    for name in ('report.json', 'original-defect.json', 'development-notes.json'):
        shutil.copyfile(args.capture / name, packet / name)
    (packet / 'original-index.json').write_bytes(original_bytes)
    shutil.copyfile(REPO / 'docs/archive/reviews/sdf-review.md', packet / 'review.md')
    shutil.copyfile(REPO / 'LICENSE', packet / 'LICENSE-project')
    files = {}
    for path in sorted(packet.rglob('*')):
        if path.is_file():
            require(not path.is_symlink(), 'packet contains link')
            data = path.read_bytes()
            files[str(path.relative_to(packet))] = {'bytes': len(data), 'sha256': sha(data)}
    archive_path = REPO / 'results/sdf_inventory_followup_evidence.tar.gz'
    index_path = REPO / 'results/sdf_inventory_followup.json'
    report_path = REPO / 'results/sdf_inventory_followup_report.json'
    require(not archive_path.exists() and not index_path.exists() and not report_path.exists(),
            'follow-up result already exists')
    with archive_path.open('xb') as output:
        with gzip.GzipFile(filename='', mode='wb', fileobj=output, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode='w') as archive:
                for name, record in files.items():
                    info = tarfile.TarInfo(name)
                    info.size = record['bytes']
                    info.mode = 0o644
                    with (packet / name).open('rb') as source:
                        archive.addfile(info, source)
    index = {'schema': 'sdf-inventory-checker-followup-v1', 'status': report['status'],
             'engineering_baseline': report['engineering_baseline'], 'netlist_sha256': report['netlist_sha256'],
             'hosted_run_id': report['hosted_run_id'], 'hosted_source_commit': report['hosted_source_commit'],
             'original_index': {'path': 'results/sdf_inventory.json', 'sha256': sha(original_bytes)},
             'original_archive': original['archive'],
             'archive': {'path': str(archive_path.relative_to(REPO)), 'bytes': archive_path.stat().st_size,
                         'sha256': sha(archive_path.read_bytes())},
             'files': files, 'auditor_sources': list(SOURCES), 'inventories': len(report['inventories']),
             'sdf_rejection_controls': len(report['negative_controls']) + len(report['traversal_regression_controls']),
             'historical_incorrect_acceptances_reproduced': sum(c['status'] == 'incorrectly_accepted' for c in reproduction['cases']),
             'limits': report['limits']}
    index_path.write_text(json.dumps(index, indent=2, sort_keys=True) + '\n')
    shutil.copyfile(args.capture / 'report.json', report_path)
    print(json.dumps(index['archive'], indent=2))


if __name__ == '__main__':
    main()
