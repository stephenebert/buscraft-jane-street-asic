#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Seal an already audited capture; refuses to replace existing result files."""
import argparse
import gzip
import json
from pathlib import Path
import shutil
import tarfile
from audit import sha, require

REPO = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--capture', type=Path, required=True)
args = parser.parse_args()
report = json.loads((args.capture / 'report.json').read_bytes())
require(report['status'] == 'passed_with_documented_limits', 'capture has no passing inventory')
for name in ('audit.py', 'run.py', 'verify.py', 'package.py', 'README.md'):
    target = args.capture / 'auditor' / name
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(Path(__file__).parent / name, target)
files = {}
for path in sorted(args.capture.rglob('*')):
    if path.is_file():
        require(not path.is_symlink(), 'capture contains link')
        data = path.read_bytes()
        files[str(path.relative_to(args.capture))] = {'bytes': len(data), 'sha256': sha(data)}
archive_path = REPO / 'results/sdf_inventory_evidence.tar.gz'
index_path = REPO / 'results/sdf_inventory.json'
require(not archive_path.exists() and not index_path.exists(), 'result already exists')
with archive_path.open('xb') as output:
    with gzip.GzipFile(filename='', mode='wb', fileobj=output, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w') as archive:
            for name in files:
                path = args.capture / name
                info = tarfile.TarInfo(name)
                info.size = path.stat().st_size; info.mode = 0o644
                with path.open('rb') as source: archive.addfile(info, source)
index = {'schema': 'sdf-inventory-supplement-v1', 'status': report['status'],
         'engineering_baseline': report['engineering_baseline'], 'netlist_sha256': report['netlist_sha256'],
         'hosted_run_id': report['hosted_run_id'], 'hosted_source_commit': report['hosted_source_commit'],
         'archive': {'path': str(archive_path.relative_to(REPO)), 'bytes': archive_path.stat().st_size,
                     'sha256': sha(archive_path.read_bytes())}, 'files': files,
         'inventories': len(report['inventories']), 'sdf_rejection_controls': len(report['negative_controls']),
         'local_hosted_comparison': report['local_hosted_comparison'], 'limits': report['limits']}
index_path.write_text(json.dumps(index, indent=2, sort_keys=True) + '\n')
print(json.dumps(index['archive'], indent=2))
