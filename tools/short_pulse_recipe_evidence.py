#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retain and independently re-audit reusable pulse source/observations.

Generated boot products stay local. A qualified requirement mismatch remains a
mismatch in the exported report; archive integrity is a separate verdict.
"""
import argparse
import copy
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text())


def encoded(value):
    return (json.dumps(value, indent=2) + '\n').encode()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def safe(name):
    path = PurePosixPath(name)
    require(bool(name) and str(path) == name and not path.is_absolute() and
            '..' not in path.parts and path != PurePosixPath('.'), 'unsafe path')


def export(run, summary, archive):
    require(not summary.exists() and not archive.exists(), 'refusing existing export')
    audit = read(run/'audit.json'); controls = read(run/'controls.json')
    require(audit['status'] == 'qualified' and audit['cases'], 'unqualified or empty experiment')
    require(not audit['observation_reaudit_only'] and audit['omitted_boot_binaries_rechecked'],
            'export requires original full binary audit')
    require(controls['status'] == 'passed', 'controls did not pass')
    require(controls['baseline_recipe_sha256'] == sha(run/'matrix/recipe.json'),
            'controls belong to another recipe')
    require(controls['rejected_count'] == len(controls['negative_controls']) and
            controls['negative_controls'] and
            all(item['rejected'] is True for item in controls['negative_controls']) and
            controls['positive_controls'] and
            all(item['passed'] is True for item in controls['positive_controls']),
            'control verdicts incomplete')
    require(read(run/'baseline-after.json')['status'] == 'passed', 'baseline changed')
    expected_exit = 2 if audit['prediction_comparison'] == 'discrepancies' else 0
    require(read(run/'launch.json')['exit_code'] == expected_exit,
            'runner exit does not preserve the requirement verdict')
    selected = {}

    def add(name):
        safe(name)
        path = run/name
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(run.resolve()),
                'unsafe export source: '+name)
        selected[name] = path.read_bytes()

    for name in ('audit.json', 'controls.json', 'report.md', 'commands.json', 'build-receipt.json',
                 'dependency-binding.json', 'check_race_window_dependencies.py', 'freeze.json',
                 'recipe.json', 'plan.json', 'programs.json', 'fixture-build.log', 'guest-build.log',
                 'matrix.log', 'audit.log', 'controls.log', 'baseline-before.json',
                 'baseline-after.json', 'predeclared-checks.json', 'launch.json'):
        add(name)
    matrix = run/'matrix'
    for name in ('recipe.json', 'plan.json', 'plan-freeze.json', 'programs.json',
                 'source-manifest.json', 'input-binaries.json', 'execution-summary.json'):
        add('matrix/'+name)
    for name, digest in read(matrix/'source-manifest.json').items():
        safe(name)
        require(sha(matrix/'sources'/name) == digest, 'frozen source changed')
        add('matrix/sources/'+name)
    for case in audit['cases']:
        name = 'matrix/'+case['variant']+'-'+case['case_id']+'/'
        for relative in ('console.log', 'simulation.log', 'execution.json', 'commands.json',
                         'results.xml', 'Makefile', 'wire/observations.json',
                         'wire/uart-isolated.json', 'wire/socket-ready.json'):
            add(name+relative)
    omissions = []
    for path in sorted(matrix.rglob('*')):
        name = path.relative_to(run).as_posix()
        if name in selected or path.is_dir():
            continue
        if path.is_symlink():
            omissions.append(dict(path=name, kind='symlink', target=str(path.readlink())))
        elif path.is_file():
            omissions.append(dict(path=name, kind='file', bytes=path.stat().st_size, sha256=sha(path)))
    selected['omissions.json'] = encoded(dict(
        scope='Omitted matrix artifacts only; external kernel/runtime and top-level fixture/guest binaries also remain local. Their identities and full audit are retained, not their bytes.',
        artifacts=omissions))
    selected['exporter.py'] = Path(__file__).read_bytes()
    manifest = {name:dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                for name, data in sorted(selected.items())}
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, 'w:gz') as tar:
        for name, data in [('manifest.json', encoded(dict(schema='short-pulse-recipe-export-v1', files=manifest))),
                           *sorted(selected.items())]:
            info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o644; info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    result = dict(schema='short-pulse-reusable-supplement-v1', report=audit, controls=controls,
        baseline_preservation=read(run/'baseline-after.json'), intent=read(run/'predeclared-checks.json'),
        evidence=dict(archive=archive.name, bytes=archive.stat().st_size, sha256=sha(archive),
                      files=len(manifest), audit_sha256=sha(run/'audit.json'), controls_sha256=sha(run/'controls.json')))
    summary.parent.mkdir(parents=True, exist_ok=True); summary.write_bytes(encoded(result))
    return dict(status='exported', archive=str(archive), files=len(manifest),
                qualification=audit['status'], expectations=audit['prediction_comparison'])


def verify(summary):
    record = read(summary)
    name = record['evidence']['archive']; safe(name)
    require(PurePosixPath(name).name == name, 'archive must be a sibling file')
    archive = summary.parent/name
    require(sha(archive) == record['evidence']['sha256'] and archive.stat().st_size == record['evidence']['bytes'],
            'archive differs')
    with tempfile.TemporaryDirectory(prefix='pulse-recipe-restored-') as directory:
        restored = Path(directory)
        with tarfile.open(archive, 'r:gz') as tar:
            members = tar.getmembers()
            require(len({m.name for m in members}) == len(members), 'duplicate archive member')
            manifest = json.load(tar.extractfile('manifest.json'))['files']
            require({m.name for m in members} == set(manifest)|{'manifest.json'}, 'archive inventory differs')
            require(len(manifest) == record['evidence']['files'], 'manifest count differs')
            for member in members:
                safe(member.name); require(member.isfile(), 'non-file archive member')
                data = tar.extractfile(member).read()
                if member.name in manifest:
                    want = manifest[member.name]
                    require(len(data) == want['bytes'] and hashlib.sha256(data).hexdigest() == want['sha256'],
                            'archived bytes differ: '+member.name)
                path = restored/member.name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
        require(sha(restored/'exporter.py') == sha(Path(__file__)), 'restoration tool differs')
        require(sha(restored/'audit.json') == record['evidence']['audit_sha256'] and
                sha(restored/'controls.json') == record['evidence']['controls_sha256'], 'audit/control receipt differs')
        require(read(restored/'audit.json') == record['report'] and read(restored/'controls.json') == record['controls'],
                'summary does not match retained receipts')
        require(read(restored/'baseline-after.json') == record['baseline_preservation'] and
                read(restored/'predeclared-checks.json') == record['intent'], 'baseline or declared intent differs')
        matrix = restored/'matrix'; sources = matrix/'sources'
        require({p.relative_to(sources).as_posix() for p in sources.rglob('*') if p.is_file()} ==
                set(read(matrix/'source-manifest.json')), 'retained source inventory differs')
        sys.path.insert(0, str(sources))
        from experiments.short_pulse_linux import audit_recipe
        require(Path(audit_recipe.__file__).resolve().is_relative_to(sources.resolve()), 'observer not from retained sources')
        actual = audit_recipe.audit(matrix, observations_only=True)
        expected = copy.deepcopy(record['report'])
        expected['observation_reaudit_only'] = True
        expected['omitted_boot_binaries_rechecked'] = False
        for case in expected['cases']:
            case['evidence_sha256'].pop('initramfs.cpio.gz')
        require(actual == expected, 'independent restored observation audit differs')
        return dict(schema='short-pulse-recipe-restoration-v1', status='passed',
            summary_sha256=sha(summary), archive_sha256=sha(archive), verified_files=len(manifest),
            source_files_verified=len(read(matrix/'source-manifest.json')),
            linux_wire_cases_reaudited=len(actual['cases']), uart_pairs_reaudited=actual['uart_comparisons'],
            requirement_outcome_preserved=actual['prediction_comparison'],
            simulation_rerun=False, omitted_boot_binaries_rechecked=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('export', 'verify'))
    parser.add_argument('--run', type=Path)
    parser.add_argument('--summary', type=Path, default=ROOT/'results/short_pulse_reusable.json')
    parser.add_argument('--archive', type=Path, default=ROOT/'results/short_pulse_reusable_evidence.tar.gz')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and args.output.exists(): parser.error('output exists')
    if args.mode == 'export' and args.run is None: parser.error('export needs --run')
    result = export(args.run, args.summary, args.archive) if args.mode == 'export' else verify(args.summary)
    if args.output: args.output.write_bytes(encoded(result))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
