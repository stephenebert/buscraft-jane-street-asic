#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Export and restore the short-pulse source/observations supplement.

Boot products stay local. Restoration rechecks public-wire evidence, not the
omitted boot binaries; the separate full local audit binds those before export.
"""
import argparse
import hashlib
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for data in iter(lambda: stream.read(1048576), b''):
            h.update(data)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def encoded(value):
    return (json.dumps(value, indent=2) + '\n').encode()


def safe_relative(name):
    path = PurePosixPath(name)
    require(bool(name) and str(path) == name and not path.is_absolute() and
            '..' not in path.parts and path != PurePosixPath('.'), 'unsafe relative path')
    return path


def export(run, summary_path, archive):
    run = Path(run).resolve()
    require(not archive.exists() and not summary_path.exists(), 'refusing existing export')
    audit = read(run/'audit.json')
    controls = read(run/'controls.json')
    require(audit['status'] == 'qualified' and len(audit['cases']) == 20, 'full audit not qualified')
    require(controls['status'] == 'passed', 'evidence controls did not pass')
    require(all(c['rejected'] for c in controls['negative_controls']), 'corruption control accepted')
    require(all(c['passed'] for c in controls['positive_controls']), 'positive control failed')
    require(read(run/'baseline-preservation-after.json')['status'] == 'passed', 'baseline changed')
    selected = {}
    for name in ('audit.json', 'audit-original.json', 'controls.json', 'build-receipt.json', 'dependency-binding.json',
                 'baseline-preservation-before.json', 'baseline-preservation-after.json',
                 'freeze.json', 'programs.json', 'launch.py', 'launch-command.json',
                 'container-command.json', 'launch-result.json', 'matrix.log',
                 'audit-commands.json', 'original-audit.log', 'repaired-audit.log', 'audit-controls.log',
                 'retained-fixture-build-receipt.json', 'reproduction-preparation.json',
                 'post-execution/audit_repaired.py', 'post-execution/startup_adapter.py'):
        selected[name] = (run/name).read_bytes()
    matrix = run/'matrix'
    for name in ('plan.json', 'plan-freeze.json', 'programs.json', 'source-manifest.json',
                 'input-binaries.json', 'execution-summary.json'):
        selected['matrix/'+name] = (matrix/name).read_bytes()
    for name, digest in sorted(read(matrix/'source-manifest.json').items()):
        safe_relative(name)
        path = matrix/'sources'/name
        require(not path.is_symlink() and path.resolve().is_relative_to((matrix/'sources').resolve()), 'unsafe source snapshot')
        require(sha(path) == digest, 'source snapshot differs: '+name)
        selected['matrix/sources/'+name] = path.read_bytes()
    for result in audit['cases']:
        name = result['variant']+'-'+result['case_id']
        for relative in ('console.log', 'simulation.log', 'execution.json', 'commands.json',
                         'results.xml', 'Makefile', 'wire/observations.json', 'wire/uart-isolated.json',
                         'wire/socket-ready.json'):
            key = 'matrix/'+name+'/'+relative
            selected[key] = (run/key).read_bytes()
    omitted = []
    for path in sorted(matrix.rglob('*')):
        key = str(path.relative_to(run))
        if key in selected or path.is_dir():
            continue
        if path.is_symlink():
            omitted.append(dict(path=key, kind='symlink', target=str(path.readlink())))
        elif path.is_file():
            omitted.append(dict(path=key, kind='file', bytes=path.stat().st_size, sha256=sha(path)))
    selected['omissions.json'] = encoded(dict(
        scope='Inventory below covers omitted matrix artifacts. External kernel/runtime/fixture/guest inputs also remain local; their identities are in input-binaries.json, dependency-binding.json and build-receipt.json. No boot products are exported.',
        artifacts=omitted))
    selected['exporter.py'] = Path(__file__).read_bytes()
    manifest = {name: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                for name, data in sorted(selected.items())}
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, 'w:gz') as tar:
        for name, data in [('manifest.json', encoded(dict(schema='short-pulse-export-manifest-v1', files=manifest))),
                           *sorted(selected.items())]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    summary = dict(schema='short-pulse-linux-supplement-v1', status='qualified',
        baseline_commit='39baefd6d366a2acd9d109141b951e8599530738',
        source_release_commit=audit['source_release_commit'],
        cases=20, linux_boots=20, isolated_uart_references=20,
        notification_cases=sum(c['observed']['notifications'] > 0 for c in audit['cases']),
        prediction_comparison=audit['prediction_comparison'],
        prediction_discrepancies=audit['prediction_discrepancies'],
        post_execution_auditor_repair=audit['post_execution_auditor_repair'],
        uart_complete_frames=sum(c['uart']['complete_frames'] for c in audit['cases']),
        uart_trace_pairs_passed=sum(c['uart']['status'] == 'passed' for c in audit['cases']),
        trigger_words=sorted({c['actual_loaded_words'] for c in audit['cases']}),
        uart_words=101, negative_controls_rejected=controls['rejected_count'],
        positive_controls_passed=len(controls['positive_controls']),
        evidence=dict(archive=archive.name, bytes=archive.stat().st_size, sha256=sha(archive),
                      full_audit_sha256=sha(run/'audit.json'), controls_sha256=sha(run/'controls.json')),
        limits=audit['limits'], results=audit['cases'])
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_bytes(encoded(summary))
    return dict(status='exported', archive=str(archive), files=len(manifest), omissions=len(omitted))


def verify(summary_path):
    summary = read(summary_path)
    archive = summary_path.parent/summary['evidence']['archive']
    require(sha(archive) == summary['evidence']['sha256'], 'archive hash differs')
    require(archive.stat().st_size == summary['evidence']['bytes'], 'archive size differs')
    with tempfile.TemporaryDirectory(prefix='short-pulse-restored-') as name:
        restored = Path(name)
        with tarfile.open(archive, 'r:gz') as tar:
            manifest = json.load(tar.extractfile('manifest.json'))['files']
            members = tar.getmembers()
            require(len(members) == len(manifest)+1 and len({m.name for m in members}) == len(members), 'duplicate/member count mismatch')
            require({m.name for m in members} == set(manifest)|{'manifest.json'}, 'member set differs')
            for member in members:
                safe_relative(member.name)
                require(member.isfile(), 'unsafe archive member type')
                data = tar.extractfile(member).read()
                if member.name != 'manifest.json':
                    wanted = manifest[member.name]
                    require(len(data) == wanted['bytes'] and hashlib.sha256(data).hexdigest() == wanted['sha256'], 'file differs: '+member.name)
                destination = restored/member.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
        require(sha(restored/'exporter.py') == sha(Path(__file__)), 'restoration tool differs from exported tool')
        require(sha(restored/'audit.json') == summary['evidence']['full_audit_sha256'], 'full audit receipt differs')
        require(sha(restored/'controls.json') == summary['evidence']['controls_sha256'], 'control receipt differs')
        matrix = restored/'matrix'
        freeze = read(matrix/'plan-freeze.json')
        sources = read(matrix/'source-manifest.json')
        require(freeze['source_manifest'] == sources, 'source freeze differs')
        require({name[len('matrix/sources/'):] for name in manifest if name.startswith('matrix/sources/')} == set(sources), 'archive source inventory differs')
        for relative, digest in sources.items():
            safe_relative(relative)
            require(sha(matrix/'sources'/relative) == digest, 'source differs: '+relative)
        require(sha(matrix/'plan.json') == freeze['plan_sha256'], 'frozen plan changed')
        require(sha(matrix/'programs.json') == freeze['programs_sha256'], 'frozen programs changed')
        # Import the retained independent observer and its retained helpers.
        sys.path.insert(0, str(matrix/'sources'))
        from experiments.short_pulse_linux import audit as observer
        from experiments.linux_integration import audit as wire_helpers, provenance as archive_helpers
        for module in (observer, wire_helpers, archive_helpers):
            require(Path(module.__file__).resolve().is_relative_to((matrix/'sources').resolve()), 'observer was not imported from retained sources')
        from experiments.short_pulse_linux.audit import validate_inventory
        plan = read(matrix/'plan.json')
        require(summary['schema'] == 'short-pulse-linux-supplement-v1' and summary['status'] == 'qualified', 'summary classification differs')
        require(summary['baseline_commit'] == plan['preserved_flex_v3_baseline'], 'baseline identity differs')
        validate_inventory(plan, read(matrix/'execution-summary.json'))
        specs = {c['id']: c for c in plan['cases']}
        programs = read(matrix/'programs.json')
        full = read(restored/'audit.json')
        require(full['status'] == 'qualified' and full['cases'] == summary['results'], 'summary results differ')
        require(summary['source_release_commit'] == full['source_release_commit'] == plan['source_release_commit'], 'source parent identity differs')
        require(summary['limits'] == full['limits'] == plan['not_established'], 'limitations differ')
        repair = full['post_execution_auditor_repair']
        require(summary['post_execution_auditor_repair'] == repair, 'repair disclosure differs')
        adapter_path = restored/'post-execution/audit_repaired.py'
        require(sha(adapter_path) == repair['adapter_sha256'], 'post-execution observer differs')
        require(sha(adapter_path.with_name('startup_adapter.py')) == repair['startup_adapter_sha256'], 'startup observer differs')
        require(sha(restored/'audit-original.json') == repair['original_full_audit_sha256'], 'original failure differs')
        spec = importlib.util.spec_from_file_location('retained_post_execution_audit', adapter_path)
        adapter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(adapter)
        changes = adapter.normalizations(matrix)
        adapter.validate_original(matrix, restored/'audit-original.json', changes)
        require(changes == repair['console']['normalizations'], 'console normalization inventory differs')
        with adapter.adapted() as (audit_observations, patched_sha):
            require(patched_sha == repair['executed_in_memory_auditor_sha256'], 'derived observer differs')
            for result in full['cases']:
                case = matrix/(result['variant']+'-'+result['case_id'])
                obs = read(case/'wire/observations.json')
                require(obs['program_words'] == programs['cases'][result['case_id']]['words'], 'trigger differs')
                require(obs['short_pulse']['uart_program_words'] == programs['uart']['words'], 'UART differs')
                for relative, digest in result['evidence_sha256'].items():
                    if relative != 'initramfs.cpio.gz':
                        require(sha(case/relative) == digest, 'observed file differs: '+relative)
                observed = audit_observations(obs, result['variant'], specs[result['case_id']],
                    (case/'console.log').read_text(), read(case/'wire/uart-isolated.json'))
                require(observed == {k:v for k,v in result.items() if k != 'evidence_sha256'}, 'restored wire audit differs')
        require(summary['uart_complete_frames'] == sum(c['uart']['complete_frames'] for c in full['cases']), 'frame total differs')
        require(summary['uart_trace_pairs_passed'] == len(full['cases']) == 20, 'case/UART count differs')
        require(summary['notification_cases'] == sum(c['observed']['notifications'] > 0 for c in full['cases']), 'notification total differs')
        require(summary['trigger_words'] == sorted({c['actual_loaded_words'] for c in full['cases']}), 'program sizes differ')
        require(summary['uart_words'] == 101 and summary['cases'] == summary['linux_boots'] == summary['isolated_uart_references'] == 20, 'run totals differ')
        require(summary['prediction_comparison'] == full['prediction_comparison'] and summary['prediction_discrepancies'] == full['prediction_discrepancies'], 'prediction summary differs')
        controls = read(restored/'controls.json')
        require(controls['status'] == 'passed' and all(c['rejected'] for c in controls['negative_controls']), 'negative control report differs')
        require(all(c['passed'] for c in controls['positive_controls']), 'positive control report differs')
        require(summary['negative_controls_rejected'] == controls['rejected_count'] == len(controls['negative_controls']), 'negative control count differs')
        require(summary['positive_controls_passed'] == len(controls['positive_controls']), 'positive control count differs')
        return dict(schema='short-pulse-restoration-audit-v1', status='passed',
            summary_sha256=sha(summary_path), archive_sha256=sha(archive),
            verified_files=len(manifest), source_files_verified=len(sources),
            raw_linux_wire_cases_reaudited=20, uart_pairs_reaudited=20,
            simulation_rerun=False, omitted_boot_binaries_rechecked=False,
            scope='Restored and re-audited all retained public-wire evidence. Full boot-binary audit is retained as the pre-export local receipt; binaries are omitted.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('export', 'verify'))
    parser.add_argument('--run', type=Path)
    parser.add_argument('--summary', type=Path, default=ROOT/'results/short_pulse_linux.json')
    parser.add_argument('--archive', type=Path, default=ROOT/'results/short_pulse_linux_evidence.tar.gz')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error('output exists')
    if args.mode == 'export' and args.run is None:
        parser.error('export requires --run')
    result = export(args.run, args.summary, args.archive) if args.mode == 'export' else verify(args.summary)
    if args.output:
        args.output.write_bytes(encoded(result))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
