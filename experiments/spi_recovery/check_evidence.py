#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore and independently re-audit the retained SPI supplement, without simulation."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
NEGATIVE_CONTROLS = ('baseline-abort-control', 'no_cs_checks-abort-control')
BASELINE_HASHES = {
    'src/flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
    'src/flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
    'src/flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, message):
    """Enforce evidence requirements even when Python assertions are disabled."""
    if not condition:
        raise AssertionError(message)


def check_negative_control(run, observed):
    """A matching stored verdict is insufficient: release must actually fail."""
    name = run['name']
    check(name in NEGATIVE_CONTROLS, 'unexpected negative control: '+name)
    check(run['suite'] == 'abort-control' and not run['alone'], 'control fixture differs: '+name)
    check(run['image'] == name.removesuffix('-abort-control'), 'control program differs: '+name)
    check(observed['passed'] is False, 'negative control passed: '+name)
    check(observed['failure_counts'].get('deselection_release_bound', 0) > 0, 'negative control did not fail release bound: '+name)


def verify():
    summary_path = ROOT/'results/spi_recovery.json'
    summary = json.loads(summary_path.read_text())
    archive = summary_path.parent/summary['evidence']['archive']
    check(sha(archive) == summary['evidence']['sha256'], 'archive hash differs')
    check(archive.stat().st_size == summary['evidence']['bytes'], 'archive size differs')
    with tempfile.TemporaryDirectory(prefix='spi-recovery-evidence-') as temporary:
        restored = Path(temporary).resolve()
        with tarfile.open(archive, 'r:gz') as tar:
            records = json.load(tar.extractfile('manifest.json'))['files']
            members = tar.getmembers()
            check(len(members) == len(records)+1, 'member count differs')
            check(len({m.name for m in members}) == len(members), 'duplicate member')
            check({m.name for m in members} == set(records)|{'manifest.json'}, 'member set differs')
            for member in members:
                destination = restored/member.name
                check(member.isfile() and destination.resolve().is_relative_to(restored), 'unsafe member')
                data = tar.extractfile(member).read()
                if member.name != 'manifest.json':
                    expected = records[member.name]
                    check(len(data) == expected['bytes'], member.name)
                    check(hashlib.sha256(data).hexdigest() == expected['sha256'], member.name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
        full = restored/'full'
        check(sha(full/'report.json') == summary['evidence']['full_report_sha256'], 'full report hash differs')
        report = json.loads((full/'report.json').read_text())
        check(report['status'] == 'passed' and report['qualification'] is True, 'report is not qualified and passed')
        controls = [run['name'] for run in report['simulations']
                    if run['name'] in NEGATIVE_CONTROLS or run['suite'] == 'abort-control']
        check(sorted(controls) == sorted(NEGATIVE_CONTROLS), 'negative control coverage differs')
        check(all(not run['alone'] for run in report['simulations']
                   if run['name'] in NEGATIVE_CONTROLS), 'negative control was isolated')
        check(report['source_hashes'] == summary['source_hashes'], 'source hash records differ')
        current_source_differences = {}
        for name, digest in BASELINE_HASHES.items():
            check(report['source_hashes'].get(name) == digest, 'captured baseline RTL differs: '+name)
            check(sha(ROOT/name) == digest, 'current production RTL differs: '+name)
        for name,digest in report['source_hashes'].items():
            check(sha(full/'source'/name) == digest, 'captured source differs: '+name)
            current = sha(ROOT/name) if (ROOT/name).is_file() else None
            if current != digest:
                current_source_differences[name] = dict(captured_sha256=digest, current_sha256=current)
        spec = importlib.util.spec_from_file_location('retained_spi_audit',
                    full/'source/experiments/spi_recovery/audit.py')
        auditor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(auditor)
        accepted = []
        audited = 0
        for run in report['simulations']:
            folder = full/run['name']
            if not run['alone']:
                observed = auditor.audit_run(folder)
                check(observed == run['audit'], 'raw audit differs: '+run['name'])
                audited += 1
                if run['name'] in NEGATIVE_CONTROLS:
                    check_negative_control(run, observed)
                if run['name'].startswith('accepted-'):
                    check(observed['passed'], run['name'])
                    comparison = auditor.compare_uart([full/(run['name']+'-isolated'), folder])
                    check(comparison['passed'], 'UART differs: '+run['name'])
                    original = run['uart_comparison']
                    for actual,wanted in zip(comparison['runs'], original['runs']):
                        check({k:v for k,v in actual.items() if k!='folder'} == {
                            k:v for k,v in wanted.items() if k!='folder'}, 'UART decode differs')
                    accepted.append(run)
        check(len(accepted) == summary['acceptance']['runs'] == 8, 'accepted run count differs')
        check(sum(s['audit']['case_count'] for s in accepted) == summary['acceptance']['cases'], 'accepted case count differs')
        check(sum(len(s['audit']['echoes']) for s in accepted) == summary['acceptance']['complete_echoes'], 'complete echo count differs')
        check(max(s['audit']['worst_release_observed_ns'] for s in accepted) == summary['acceptance']['worst_release_observed_ns'], 'worst release observation differs')
        return dict(schema='spi-recovery-restoration-audit-v1', status='passed',
                    evidence_sha256=sha(archive), summary_sha256=sha(summary_path),
                    verified_archive_files=len(records), source_files_verified=len(report['source_hashes']),
                    current_production_rtl_matches=True,
                    current_source_differences=current_source_differences,
                    current_helpers_executed=False,
                    raw_runs_reaudited=audited, uart_pairs_reaudited=len(accepted),
                    negative_controls_rejected=len(controls),
                    accepted_cases=summary['acceptance']['cases'],
                    simulation_rerun=False, physical_flow_rerun=False,
                    scope='Restored historical source and observations; current helper differences are reported, '
                          'not re-executed. No new simulation or current-helper qualification.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error('output already exists')
    try:
        result = verify()
    except Exception as error:
        result = dict(schema='spi-recovery-restoration-audit-v1', status='failed', failure=str(error))
    text = json.dumps(result,indent=2)+'\n'
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(text)
    print(text,end='')
    return 0 if result['status']=='passed' else 1


if __name__=='__main__':
    raise SystemExit(main())
