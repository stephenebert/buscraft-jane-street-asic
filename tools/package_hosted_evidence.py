#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package same-run hosted evidence without Actions artifact storage."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def contained_file(path, root):
    relative = path.relative_to(root)
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise SystemExit('Evidence includes a symlink; inspect before packaging: ' + str(current))
    if not path.resolve().is_relative_to(root):
        raise SystemExit('Evidence escapes the workspace: ' + str(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = root / 'build/hosted-evidence'
    out.mkdir(parents=True, exist_ok=True)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    if commit != os.environ['GITHUB_SHA']:
        raise SystemExit('Checkout differs from workflow commit')
    receipt = {
        'schema': 'hosted-flex-v3-release-evidence-v1',
        'repository': os.environ['GITHUB_REPOSITORY'],
        'commit': commit,
        'run_id': os.environ['GITHUB_RUN_ID'],
        'run_attempt': os.environ['GITHUB_RUN_ATTEMPT'],
        'transport': 'private draft release; no Actions artifacts',
        'scope': 'Pinned official tools with adapted workspace orchestration',
        'limits': ['Functional gate tests without SDF delays', 'No board or silicon measurements'],
    }
    if args.probe:
        (out / 'transport-probe.json').write_text(json.dumps(receipt, indent=2) + '\n')
        return
    receipt['steps'] = json.loads(os.environ['HOSTED_STEPS'])
    # Source archive binds scripts and tests as well as the hardware files.
    subprocess.run(['git', 'archive', '--format=tar.gz', '-o', str(out / 'source.tar.gz'), commit], cwd=root, check=True)
    candidates = [
        'src', 'info.yaml', 'LICENSE', 'runs/wokwi', 'tt_submission',
        'tt/precheck/reports', 'test/results.xml', 'test/tb.vcd', 'test/tb.fst', 'test/output',
        'build/hosted-workspace-audit.json', 'build/hosted-actions',
        'build/hosted-evidence/source.tar.gz', 'build/hosted-evidence/transport-probe.json',
    ]
    receipt['missing_paths'] = [name for name in candidates if not (root / name).exists()]
    receipt['tool_commits'] = {}
    for name in ('tt', 'build/official-action'):
        result = subprocess.run(['git', '-C', str(root / name), 'rev-parse', 'HEAD'], capture_output=True, text=True)
        receipt['tool_commits'][name] = result.stdout.strip() if result.returncode == 0 else None
    receipt['python_dependencies'] = {}
    for stage in ('gds', 'precheck', 'gl_test'):
        python = Path(os.environ.get('RUNNER_TEMP', '/nonexistent')) / ('hosted-' + stage + '-venv/bin/python')
        if python.is_file():
            result = subprocess.run([str(python), '-m', 'pip', 'freeze'], capture_output=True, text=True)
            receipt['python_dependencies'][stage] = {'returncode': result.returncode, 'requirements': result.stdout.splitlines(), 'stderr': result.stderr}
        else:
            receipt['python_dependencies'][stage] = {'missing': True}
    paths = set()
    for name in candidates:
        path = root / name
        contained_file(path, root)
        if path.is_file():
            paths.add(path)
        elif path.is_dir():
            paths.update(p for p in path.rglob('*') if p.is_file())
    # Do not follow links into a runner's home or PDK; missing evidence fails audit.
    for path in paths:
        contained_file(path, root)
    receipt['files'] = {str(path.relative_to(root)): {'bytes': path.stat().st_size, 'sha256': digest(path)} for path in sorted(paths)}
    record = out / 'run-receipt.json'
    record.write_text(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
    paths.add(record)
    archive = out / 'hosted-evidence.tar.gz'
    with tarfile.open(archive, 'w:gz') as bundle:
        for path in sorted(paths):
            bundle.add(path, arcname=str(path.relative_to(root)), recursive=False)
    if archive.stat().st_size >= 2 * 1024 ** 3:
        raise SystemExit('Evidence exceeds the 2 GiB release attachment limit')
    (out / 'SHA256SUMS').write_text(''.join(digest(path) + '  ' + path.name + '\n' for path in (archive, record)))
    print('Evidence packaged:', archive.stat().st_size, 'bytes')


if __name__ == '__main__':
    main()
