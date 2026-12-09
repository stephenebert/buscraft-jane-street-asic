#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package source and observed evidence; omit rebuilt Linux executables.

This is an evidence supplement, not a replacement for the consolidated release.
Run after committing the experiment source and qualifying the completed matrix.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--matrix', type=Path, required=True)
    p.add_argument('--audit', type=Path, required=True)
    p.add_argument('--controls', type=Path, required=True)
    p.add_argument('--original-audit', type=Path, required=True)
    p.add_argument('--prior-attempt', type=Path, required=True)
    p.add_argument('--dependency-binding-report', type=Path, required=True)
    p.add_argument('--dependency-controls', type=Path, required=True)
    p.add_argument('--fixture-build-receipt', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    git = lambda *args: subprocess.check_output(['git', '-C', str(ROOT), *args])
    if git('status', '--porcelain', '--untracked-files=all').strip():
        raise ValueError('Commit source before packaging')
    if a.output.exists():
        raise ValueError('Refusing existing package')
    report = json.loads(a.audit.read_text())
    if report['status'] != 'qualified' or len(report['cases']) != 30:
        raise ValueError('Full independently qualified matrix required')
    controls = json.loads(a.controls.read_text())
    if controls['status'] != 'passed':
        raise ValueError('Evidence controls have not passed')
    dependency = json.loads(a.dependency_binding_report.read_text())
    dependency_controls = json.loads(a.dependency_controls.read_text())
    inputs = json.loads((a.matrix/'input-binaries.json').read_text())
    association = dependency.get('matrix_association') or {}
    if dependency['status'] != 'passed' or association.get('input_binaries_sha256') != digest((a.matrix/'input-binaries.json').read_bytes()) or association.get('original_freeze_sha256') != digest((a.matrix/'plan-freeze.json').read_bytes()):
        raise ValueError('Dependency provenance is not associated with this exact matrix')
    if any(inputs[k] != v for k,v in dependency['accepted_binary_identities'].items()):
        raise ValueError('Accepted dependency bytes differ from executed input identities')
    if digest((ROOT/'tools/check_race_window_dependencies.py').read_bytes()) != dependency['checker_sha256']:
        raise ValueError('Committed dependency checker differs from recorded checker')
    if dependency_controls['status'] != 'passed' or dependency_controls['checker_sha256'] != dependency['checker_sha256'] or dependency_controls['accepted_input_binaries_sha256'] != association['input_binaries_sha256']:
        raise ValueError('Dependency controls are not bound to these inputs/checker')
    build_receipt = json.loads(a.fixture_build_receipt.read_text())
    if any(c['exit_code'] for c in build_receipt['commands']):
        raise ValueError('Fixture/guest build failed')
    for name, sha in build_receipt['sha256'].items():
        if digest((ROOT/name).read_bytes()) != sha:
            raise ValueError('Fixture build input/output changed: '+name)
    for field, suffix in (('fixture_sha256','race-window-fixture.ko'),('guest_sha256','race-window-guest')):
        if [v for k,v in build_receipt['sha256'].items() if k.endswith('/'+suffix)] != [inputs[field]]:
            raise ValueError('Built fixture/guest differs from executed binary')
    source_manifest = json.loads((a.matrix/'source-manifest.json').read_text())
    freeze = json.loads((a.matrix/'plan-freeze.json').read_text())
    plan = json.loads((a.matrix/'plan.json').read_text())
    profile_name = report.get('hardware_profile', 'legacy-v1')
    engine = report.get('engine', 0)
    if profile_name not in ('legacy-v1', 'flex-v2') or type(engine) is not int or engine not in ((0, 1) if profile_name == 'flex-v2' else (0,)):
        raise ValueError('Invalid audited hardware profile or engine')
    suite = json.loads((a.matrix/'execution-summary.json').read_text())
    for record in (freeze, suite, *report['cases'], *suite['cases']):
        if (record.get('hardware_profile', 'legacy-v1'), record.get('engine', 0)) != (profile_name, engine):
            raise ValueError('Hardware profile or engine differs across evidence')
    for key, file in (('plan_sha256', 'plan.json'), ('source_manifest_sha256', 'source-manifest.json')):
        if report[key] != digest((a.matrix/file).read_bytes()):
            raise ValueError('Audit belongs to different evidence: '+file)
    if digest((ROOT/'experiments/race_window/plan.json').read_bytes()) != report['plan_sha256'] or freeze['plan_sha256'] != report['plan_sha256']:
        raise ValueError('Committed, frozen and executed predictions differ')
    if digest((ROOT/'experiments/race_window/prediction-notes.md').read_bytes()) != freeze['prediction_notes_sha256']:
        raise ValueError('Committed prediction notes differ from pre-execution freeze')
    if freeze['runtime_image'] != report['runtime_image']:
        raise ValueError('Frozen runtime differs from audited runtime')
    expected_cases = {(v, c['id']) for v in ('old','race_fix','complete_fix') for c in plan['cases']}
    actual_cases = [(c['variant'],c['case_id']) for c in report['cases']]
    if len(actual_cases) != len(expected_cases) or set(actual_cases) != expected_cases:
        raise ValueError('Audit case inventory differs from executed plan')
    for case in report['cases']:
        directory = a.matrix/(case['variant']+'-'+case['case_id'])
        hashes = case['evidence_sha256']
        if set(hashes) != {'console.log','wire/observations.json','execution.json','commands.json','initramfs.cpio.gz'}:
            raise ValueError('Unexpected audited evidence inventory')
        for name, sha in hashes.items():
            if digest((directory/name).read_bytes()) != sha:
                raise ValueError('Raw evidence differs from accepted audit: '+str(directory/name))
    repair = report.get('post_observation_parser_repair')
    if repair:
        if digest(a.original_audit.read_bytes()) != repair['original_auditor_report_sha256']:
            raise ValueError('Wrong retained original auditor report')
        if digest((ROOT/'experiments/race_window/audit_console.py').read_bytes()) != repair['adapter_source_sha256']:
            raise ValueError('Committed parser adapter differs from audited adapter')
        if controls.get('adapter_source_sha256') != repair['adapter_source_sha256']:
            raise ValueError('Controls used a different parser adapter')
    elif a.original_audit.read_bytes() != a.audit.read_bytes():
        raise ValueError('Original and final reports differ without a disclosed adapter')
    for name, sha in source_manifest.items():
        if digest((ROOT/name).read_bytes()) != sha:
            raise ValueError('Execution source differs from committed source: '+name)
    commit = git('rev-parse', 'HEAD').decode().strip()
    branch = git('symbolic-ref', '--quiet', '--short', 'HEAD').decode().strip()
    contents = {}
    with tarfile.open(fileobj=io.BytesIO(git('archive', '--format=tar', 'HEAD'))) as archive:
        for member in archive.getmembers():
            if member.isfile():
                contents['source/'+member.name] = archive.extractfile(member).read()
            elif not member.isdir():
                raise ValueError('Unsupported source archive entry: '+member.name)
    with tempfile.TemporaryDirectory(prefix='race-window-bundle-') as tmp:
        bundle = Path(tmp)/'source.bundle'
        subprocess.run(['git', '-C', str(ROOT), 'bundle', 'create', str(bundle), 'HEAD', branch], check=True)
        subprocess.run(['git', '-C', str(ROOT), 'bundle', 'verify', str(bundle)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        contents['source.bundle'] = bundle.read_bytes()
    omitted = []
    def add_evidence(directory, prefix):
        for file in sorted(directory.rglob('*')):
            if not file.is_file():
                continue
            relative = file.relative_to(directory)
            name = str(relative)
            # Sources have a separate full-history export. Keep raw records,
            # logs and receipts, but do not redistribute Linux/toolchain builds.
            if any(part in ('rootfs', 'sim_build', 'sources', '__pycache__') for part in relative.parts):
                continue
            if file.suffix in ('.gz', '.ko', '.vvp'):
                omitted.append(dict(path=prefix+'/'+name, sha256=digest(file.read_bytes()), bytes=file.stat().st_size))
                continue
            if file.suffix not in ('.json', '.log', '.xml') and file.name != 'Makefile':
                continue
            contents[prefix+'/'+name] = file.read_bytes()
    add_evidence(a.matrix, 'evidence/accepted')
    add_evidence(a.prior_attempt, 'evidence/interrupted-attempt')
    for path, name in ((a.audit, 'audit.json'), (a.controls, 'controls.json'),
                       (a.original_audit, 'original-audit.json'),
                       (a.dependency_binding_report, 'dependency-binding.json'),
                       (a.dependency_controls, 'dependency-controls.json'),
                       (a.fixture_build_receipt, 'fixture-build-receipt.json')):
        contents['evidence/'+name] = path.read_bytes()
    for command in build_receipt['commands']:
        log = ROOT/command['log']
        contents['evidence/fixture-build-logs/'+log.name] = log.read_bytes()
    # Preserve the exact earlier observer/bench snapshots when an attempt used
    # different source, without duplicating all baseline sources twice.
    for label, directory in (('accepted', a.matrix), ('interrupted-attempt', a.prior_attempt)):
        for file in sorted((directory/'sources/experiments/race_window').glob('*')):
            if file.is_file():
                contents['evidence/'+label+'/frozen-experiment-source/'+file.name] = file.read_bytes()
    export = dict(schema='race-window-source-observations-export-v1', source_commit=commit,
                  base_release_commit=report['source_release_commit'],
                  hardware_profile=profile_name, engine=engine,
                  audit_sha256=digest(a.audit.read_bytes()), controls_sha256=digest(a.controls.read_bytes()),
                  omitted_generated_binaries=omitted,
                  limits='Source and observations, not a bootable Linux image. Binary binding was checked before export; rebuild dependencies and rerun to create a new fully auditable boot record. Raw interrupted attempts are retained. No new clean dependency build is claimed.')
    contents['EXPORT.json'] = (json.dumps(export, indent=2)+'\n').encode()
    contents['README.txt'] = (f'''Interrupt-race boundary supplement
Source commit: {commit}
Hardware profile: {profile_name}; engine: {engine}

Read source/docs/archive/reviews/race-window-review.md and evidence/audit.json.
The original consolidated release remains separate and unchanged.
The original observer failure and the interrupted first attempt are retained.
EXPORT.json distinguishes saved observations from omitted Linux binaries.

Restore full source history:
  git clone --branch {branch} source.bundle reproduced-source
  cd reproduced-source
  git checkout --detach {commit}

Follow experiments/race_window/README.md for the fresh-dependency route or
reuse explicitly identified local dependencies. The sweep reproducer rebuilds
its new guest and measurement fixture, executes all 30 cases, and audits them.
The archived full audit checked actual boot archives before binary omission;
it cannot be rerun against an export with those boot archives absent. A new
execution reconstructs them and yields its own evidence and hashes.

Preserve LICENSE, NOTICE and file-level licenses. No share/publication action
is performed by this packager.
''').encode()
    manifest = {name: dict(bytes=len(data), sha256=digest(data)) for name, data in sorted(contents.items())}
    contents['MANIFEST.json'] = (json.dumps(manifest, indent=2)+'\n').encode()
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(a.output, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name, data in sorted(contents.items()):
            z.writestr(name, data)
    with zipfile.ZipFile(a.output) as z:
        if z.testzip() is not None or set(z.namelist()) != set(contents):
            raise ValueError('Archive inventory/CRC mismatch')
        for name, record in manifest.items():
            data = z.read(name)
            if digest(data) != record['sha256'] or len(data) != record['bytes']:
                raise ValueError('Archive byte mismatch: '+name)
    receipt = dict(status='packaged_and_byte_verified', source_commit=commit,
                   hardware_profile=profile_name, engine=engine,
                   archive=str(a.output), bytes=a.output.stat().st_size,
                   sha256=digest(a.output.read_bytes()), members=len(contents))
    a.output.with_suffix('.receipt.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
