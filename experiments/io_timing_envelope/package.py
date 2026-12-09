#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package a corrected audit and source binding, referencing the untouched original archive."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

from audit import exit_code
from binding import CHECKER_FILES, SOURCE_FILES
from derive import sha
from restore import restore, save
from run import check

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--restoration', type=Path, required=True, help='New directory for the corrected restoration.')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--summary', type=Path, required=True)
    parser.add_argument('--tests', type=Path, required=True, help='Saved regression-test receipt.')
    args = parser.parse_args()
    output, summary_path = args.output.resolve(), args.summary.resolve()
    check(output != summary_path, 'Archive and summary paths must be different')
    check(not output.exists() and not summary_path.exists(), 'Refusing to replace an existing follow-up packet')
    receipt = restore(args.restoration, verify_followup=False)
    original = json.loads((ROOT / 'results/io_timing_envelope.json').read_text())
    result = json.loads((args.restoration / 'audit.json').read_text())
    binding = json.loads((args.restoration / 'source-binding.json').read_text())
    files = {}
    sources = [ROOT / 'LICENSE', ROOT / 'NOTICE', ROOT / 'docs/io-timing-envelope.md',
               ROOT / 'experiments/clock_envelope/restore.py',
               *(ROOT / name for name in CHECKER_FILES), *(ROOT / name for name in SOURCE_FILES),
               *sorted(HERE.glob('*'))]
    for path in sources:
        if path.is_file():
            files['source/' + path.relative_to(ROOT).as_posix()] = path.read_bytes()
    for name in ('audit.json', 'source-binding.json', 'verification.json'):
        files[name] = (args.restoration / name).read_bytes()
    tests = json.loads(args.tests.read_text())
    check(tests['status'] == 'passed' and tests['failures'] == tests['errors'] == tests['skips'] == 0,
          'Regression checks did not pass')
    check(tests['auditor_sha256'] == sha(HERE / 'audit.py')
          and tests['test_source_sha256'] == sha(HERE / 'test_verdict.py'),
          'Regression checks refer to different source bytes')
    files['tests.json'] = args.tests.read_bytes()
    inventory = {name: {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
                 for name, data in sorted(files.items())}
    inventory_bytes = (json.dumps(inventory, indent=2, sort_keys=True) + '\n').encode()
    files['inventory.json'] = inventory_bytes
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, filename='') as compressed:
        with tarfile.open(fileobj=compressed, mode='w') as archive:
            for name, data in sorted(files.items()):
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(data), 0o644, 0
                archive.addfile(info, io.BytesIO(data))
    summary = {'schema': 'io-timing-envelope-followup-v1',
               'integrity_status': receipt['integrity_status'],
               'engineering_verdict': result['engineering_verdict'],
               'audit': result, 'source_binding': binding,
               'original_evidence': original['evidence'],
               'original_summary_sha256': sha(ROOT / 'results/io_timing_envelope.json'),
               'evidence': {'path': output.relative_to(ROOT).as_posix(), 'sha256': sha(output),
                            'bytes': output.stat().st_size, 'files': len(inventory),
                            'inventory_sha256': hashlib.sha256(inventory_bytes).hexdigest()},
               'limits': result['limits'] + [binding['scope']],
               'solver_executed': False}
    save(summary_path, summary)
    print(json.dumps({'evidence': summary['evidence'], 'engineering_verdict': result['engineering_verdict']}, indent=2))
    # Keep the complete packet even when its engineering result is unfavorable.
    return exit_code(result)


if __name__ == '__main__':
    sys.exit(main())
