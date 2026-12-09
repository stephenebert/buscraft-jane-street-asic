#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package completed local 40 MHz checks without promoting the hardware candidate.

Requires a passing independent audit, all nine official prechecks and matching
routed/RTL/mapped application observations. Existing results are never replaced.
Only bound physical files and final exports are retained, not every flow stage.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.hardware_extension.run import cases, decode_uart, parse_result
from experiments.hardware_physical.audit import BASELINE, CORE, TOP, CORNERS, require, sha
from experiments.hardware_physical.precheck import CHECKS


def read(path):
    return json.loads(Path(path).read_text())


def child(directory, name):
    path = (directory / name).resolve()
    require(path.is_relative_to(directory.resolve()), 'evidence path escapes its directory: ' + name)
    return path


class Files:
    def __init__(self, snapshot_manifests=()):
        self.items = {}
        self.snapshots = {}
        self.bindings = []
        for manifest in snapshot_manifests:
            manifest = Path(manifest).resolve()
            value = read(manifest)
            require(value.get('schema') == 'buscraft-audit-source-snapshots-v1'
                    and isinstance(value.get('sources'), dict), 'unknown source snapshot manifest')
            self.add(manifest)
            for original, item in value['sources'].items():
                require(Path(original).is_absolute(), 'snapshot original path must be absolute')
                snapshot = child(manifest.parent, item['snapshot'])
                require(type(item['bytes']) is int and item['bytes'] >= 0
                        and snapshot.stat().st_size == item['bytes'], 'source snapshot size differs')
                self.add(snapshot, item['sha256'])
                key = (str(Path(original).absolute()), item['sha256'])
                self.snapshots.setdefault(key, snapshot)

    def add(self, path, expected=None):
        path = Path(path).absolute()
        require(path.is_file(), 'missing evidence: ' + str(path))
        digest = sha(path)
        require(expected is None or digest == expected, 'changed evidence: ' + str(path))
        if path.is_relative_to(ROOT):
            name = 'project/' + path.relative_to(ROOT).as_posix()
        else:
            key = hashlib.sha256(str(path).encode()).hexdigest()[:20]
            name = 'external/' + key + '/' + path.name
        item = dict(source=str(path), sha256=digest, bytes=path.stat().st_size)
        require(name not in self.items or self.items[name] == item, 'archive path collision: ' + name)
        self.items[name] = item
        return digest

    def tree(self, directory, exclude=()):
        for path in sorted(directory.rglob('*')):
            if path.is_file() and path.suffix not in exclude and '__pycache__' not in path.parts:
                self.add(path)

    def bound(self, path, expected, snapshot=None):
        """Retain audited bytes, naming a historical snapshot honestly."""
        original = Path(path).absolute()
        source = original
        if not source.is_file() or sha(source) != expected:
            source = (Path(snapshot).resolve() if snapshot is not None else
                      self.snapshots.get((str(original), expected)))
            require(source is not None, 'missing audited bytes or matching snapshot: ' + str(original))
        digest = self.add(source, expected)
        binding = dict(original=str(original), retained=str(source), sha256=digest,
                       historical_snapshot=source != original)
        if binding not in self.bindings: self.bindings.append(binding)
        return source


def setup_profile(audit, prepared, measured, declaration):
    """New 2 ns optimizer policy must still earn >=0.5 ns under old constraints."""
    name = prepared.get('optimization_profile', 'default')
    require(name in ('default', 'setup-margin-2ns'), 'unsupported accepted optimizer profile')
    require(audit.get('optimization_profile', 'default') == name, 'audit optimization profile differs')
    if 'optimization_profile' in prepared:
        require(declaration == {'profile': name}, 'optimization declaration differs')
    else:
        require(declaration is None, 'undeclared optimization configuration')
    target = 0.0 if name == 'default' else 0.5
    settings = {} if name == 'default' else {
        'PL_RESIZER_SETUP_SLACK_MARGIN': 2.0, 'GRT_RESIZER_SETUP_SLACK_MARGIN': 2.0}
    corners = {corner: measured.get('timing__setup__ws__corner:'+corner) for corner in CORNERS}
    require(all(type(value) in (float,int) and math.isfinite(value) for value in corners.values()),
            'missing or invalid raw setup slack')
    minimum = min(corners.values())
    require(minimum >= target, 'raw setup slack is below unchanged acceptance target')
    details = audit['sections']['physical_metrics']['details']['corners']
    require(set(details) == set(CORNERS) and all(details[c]['timing__setup__ws'] == v for c,v in corners.items()),
            'audit setup corners differ from final raw metrics')
    # Legacy default audits predate these additive optimizer fields.
    if name != 'default' or 'minimum_setup_target_ns' in audit:
        require(type(audit.get('minimum_setup_target_ns')) in (int,float)
                and audit['minimum_setup_target_ns'] == target, 'audit setup target differs')
        require(audit.get('optimizer_setting_changes') == settings, 'audit optimizer settings differ')
        check = audit.get('setup_margin_check', {})
        require(check.get('status') == 'passed' and check.get('profile') == name
                and type(check.get('required_minimum_ns')) in (int,float)
                and check['required_minimum_ns'] == target and check.get('minimum_setup_ns') == minimum
                and check.get('setup_by_corner_ns') == corners, 'setup margin acceptance receipt differs')
    return dict(profile=name, optimizer_setting_changes=settings,
                required_minimum_ns=target, minimum_setup_ns=minimum, setup_by_corner_ns=corners)


def retain_rejected(directory, files):
    """Preserve a completed 1 ns trial that missed the fixed 0.5 ns target."""
    directory = Path(directory).resolve()
    audit = read(directory/'audit.json')
    require(audit.get('schema') == 'buscraft-hardware-physical-audit-v1'
            and audit.get('status') == 'failed' and audit.get('baseline_commit') == BASELINE
            and audit.get('candidate_core_sha256') == CORE and audit.get('clock_mhz') == 40
            and audit.get('baseline_replaced') is False
            and audit.get('optimization_profile') == 'setup-margin-1ns'
            and audit.get('minimum_setup_target_ns') == 0.5
            and audit.get('optimizer_setting_changes') == {
                'PL_RESIZER_SETUP_SLACK_MARGIN': 1.0, 'GRT_RESIZER_SETUP_SLACK_MARGIN': 1.0}
            and audit.get('physical_metric_checks') == 28 and audit.get('physical_metric_errors') == [],
            'not the rejected 1 ns setup-margin trial')
    sections = audit['sections']
    required = {'source_and_runtime','physical_metrics','export_identity','timing_coverage',
                'physical_check_scope','stage_warning_inventory'}
    require(set(sections) == required and sections['physical_metrics']['status'] == 'failed'
            and all(sections[n]['status'] == 'passed' for n in required-{'physical_metrics'}),
            'rejected trial has an unrelated section failure')
    error = sections['physical_metrics']['error']
    require(audit['errors'] == ['physical_metrics: '+error]
            and error.startswith('setup-margin-1ns minimum setup slack ')
            and error.endswith(' ns is below 0.500 ns target'), 'rejected trial failure differs')
    retained = {}
    for name,item in audit['evidence'].items():
        path = files.bound(name, item['sha256'])
        require(path.stat().st_size == item['bytes'], 'rejected audited evidence size differs')
        retained[name] = str(path)
    auditor = files.bound(ROOT/'experiments/hardware_physical/audit.py', audit['audit_source_sha256'])
    preparations = [name for name in retained if name.endswith('/preparation.json')]
    require(len(preparations) == 1, 'rejected trial lacks unique preparation')
    prepared = read(retained[preparations[0]])
    physical = str(Path(preparations[0]).parent)
    require(prepared.get('optimization_profile') == 'setup-margin-1ns'
            and read(retained[physical+'/input/optimization.json']) == {'profile':'setup-margin-1ns'},
            'rejected trial optimizer declaration differs')
    metric_paths = [path for name,path in retained.items() if name.endswith('/runs/candidate/final/metrics.json')]
    require(len(metric_paths) == 1, 'rejected trial lacks unique final metrics')
    metrics = read(metric_paths[0])
    values = {c:metrics.get('timing__setup__ws__corner:'+c) for c in CORNERS}
    require(all(type(v) in (int,float) and math.isfinite(v) for v in values.values())
            and 0 <= min(values.values()) < 0.5, 'rejected margin not evidenced by raw metrics')
    require(error == f'setup-margin-1ns minimum setup slack {min(values.values()):.9f} ns is below 0.500 ns target',
            'rejected failure message differs from raw minimum')
    files.tree(directory)
    return dict(path=str(directory/'audit.json'), status='failed', sha256=sha(directory/'audit.json'),
                optimization_profile='setup-margin-1ns', required_minimum_ns=0.5,
                minimum_setup_ns=min(values.values()), setup_by_corner_ns=values,
                failure=error, bound_files=retained, audit_source_retained=str(auditor),
                unavailable_bound_files=[])


def verify_xml(path):
    tree = ET.parse(path)
    checks = tree.findall('.//testcase')
    require([case.get('name') for case in checks] == CHECKS, 'missing or unexpected official prechecks')
    require(not any(tree.findall('.//' + tag) for tag in ('error', 'failure', 'skipped')),
            'official precheck contains a failure, error or skip')
    for suite in tree.iter():
        if suite.tag in ('testsuite', 'testsuites'):
            for name in ('errors', 'failures', 'skipped'):
                require(int(suite.get(name, '0')) == 0, 'nonzero XML suite count: ' + name)
    return [case.get('name') for case in checks]


def replay(directory, files, expected_kind, netlist=None):
    report = read(directory / 'report.json')
    require(report.get('schema') == 'buscraft-byte-operations-v1' and report.get('status') == 'pass'
            and report.get('clock_period_ns') == 25 and report.get('frozen_baseline') == BASELINE
            and report.get('application_kind') == expected_kind
            and report.get('compiled_from_snapshots') is True and report.get('inputs_unchanged') is True,
            'not a passing 40 MHz replay: ' + str(directory))
    sources, snapshots = report['source_hashes'], report['source_snapshots']
    require(set(sources) == set(snapshots), 'source snapshot manifest differs')
    core = str(ROOT / 'experiments/hardware_extension/rtl/flex_core.v')
    require(sources.get(core) == CORE, 'replay used another candidate core')
    for source, digest in sources.items():
        snapshot = Path(snapshots[source]).resolve()
        require(snapshot.is_relative_to(directory), 'replay snapshot is outside replay directory')
        files.add(snapshot, digest)
        files.bound(source, digest, snapshot=snapshot)
    for source, digest in report['tool_hashes'].items():
        require(sha(source) == digest, 'replay tool changed: ' + source)
    observed_names = {path.name for path in directory.iterdir() if path.is_file()
                      and path.suffix in ('.log', '.csv', '.txt', '.json', '.hex')
                      and path.name != 'report.json'}
    require(set(report['observation_hashes']) == observed_names, 'incomplete observation hash manifest')
    for name, digest in report['observation_hashes'].items():
        files.add(child(directory, name), digest)
    files.add(directory / 'application_generated.v', report['generated_testbench_sha256'])
    for name, record in report['programs'].items():
        program = child(directory, name)
        files.add(program, record['sha256'])
        require(len(program.read_text().splitlines()) == record['words'], 'firmware word count differs')
    planned = cases()
    require(read(directory / 'cases.json') == planned and len(planned) == 45, 'replay case plan differs')
    with (directory / 'responses.csv').open() as stream:
        responses = list(csv.DictReader(stream))
    require(len(responses) == 45, 'replay did not record all 45 cases')
    for case, row in zip(planned, responses):
        require(row['case'] == case['id'] and all(int(row[key], 16) == case['expected']
                for key in ('pin_response', 'host_snapshot', 'expected')), 'replay response oracle mismatch')
    app = report['application']
    raw = parse_result((directory / 'application.log').read_text(), application=True)
    require(all(app[key] == value for key, value in raw.items()) and raw['cases'] == 45,
            'raw replay result differs from report')
    unit = parse_result((directory/'core.log').read_text())
    require(report.get('application_only') is False and report.get('core') == unit
            and unit == {'cases':7428,'assertions':23060}, 'core unit suite is missing or differs')
    unit_source = str(ROOT/'experiments/hardware_extension/core_tb.v')
    unit_snapshot = Path(snapshots[unit_source])
    require(unit_snapshot.read_text().count('always #25 clk=~clk;') == 1
            and report['core_compile_command'].count(str(unit_snapshot)) == 1
            and report['core_compile_command'].count(snapshots[core]) == 1,
            'retained core suite does not use the original fixed 50 ns RTL fixture')
    bits = (directory / 'uart-bits.txt').read_text().strip()
    require(len(bits) == app['peer_cycles'] and set(bits) <= {'0', '1'}, 'incomplete UART trace')
    frames = decode_uart(bits)
    require(len(frames) == app['independently_decoded_uart_frames'] and app['uart_value'] == 0xA5
            and app['uart_period_clocks'] == 128 and app['sclk_period_clocks'] == 64
            and app['sclk_hz'] == 625000 and app['uart_baud'] == 312500
            and app['total_payload_bytes'] == sum(case['length'] for case in planned)
            and app['per_byte_host_service'] is False, 'replay application totals differ')
    command = report['application_compile_command']
    require('-DFUNCTIONAL' in command and '-Pbyte_ops_application_tb.HALF_PERIOD_NS=12.5' in command
            and command.count(str(directory / 'application_generated.v')) == 1,
            'replay compiler did not select the 40 MHz functional fixture')
    if netlist is not None:
        netlist = netlist.resolve()
        # The completed routing-stage netlist may be replayed while layout
        # checks finish. Require its captured bytes to equal the final export.
        compiled = [source for source, digest in sources.items()
                    if source.endswith('.nl.v') and digest == sha(netlist)
                    and command.count(snapshots[source]) == 1]
        require(len(compiled) == 1, 'compiler did not use a captured netlist identical to final export')
        require(snapshots[core] not in command, 'routed replay compiled candidate RTL instead of netlist')
    files.tree(directory, exclude=('.vvp',))
    return report


def package(args):
    physical, audit_root, precheck_root, replay_root = [getattr(args, name).resolve() for name in
        ('physical_root', 'audit_root', 'precheck_root', 'replay_root')]
    output = args.output.resolve()
    archive = output.with_name(output.stem + '_evidence.tar.gz')
    require(output.parent == ROOT / 'results' and output.suffix == '.json', 'choose a fresh results/*.json')
    require(not output.exists() and not archive.exists(), 'result or archive already exists; preserve it')
    files = Files(getattr(args, 'source_snapshot_manifest', ()))
    audit = read(audit_root / 'audit.json')
    require(audit.get('schema') == 'buscraft-hardware-physical-audit-v1' and audit.get('status') == 'passed'
            and audit.get('errors') == [] and audit.get('baseline_commit') == BASELINE
            and audit.get('candidate_core_sha256') == CORE and audit.get('clock_mhz') == 40
            and audit.get('baseline_replaced') is False and audit.get('physical_metric_checks') == 28
            and audit.get('physical_metric_errors') == [], 'physical audit did not pass')
    required = {'source_and_runtime', 'physical_metrics', 'export_identity', 'timing_coverage',
                'physical_check_scope', 'stage_warning_inventory'}
    require(set(audit['sections']) == required and all(section['status'] == 'passed'
            for section in audit['sections'].values()), 'physical audit sections incomplete')
    require(str(physical / 'preparation.json') in audit['evidence'], 'audit belongs to another physical run')
    for name, item in audit['evidence'].items():
        retained = files.bound(name, item['sha256'])
        require(retained.stat().st_size == item['bytes'], 'audited evidence size changed')
    files.bound(ROOT / 'experiments/hardware_physical/audit.py', audit['audit_source_sha256'])
    files.tree(audit_root)
    # Preserve any earlier audit of this exact run, including failed observations.
    previous_audits = []
    for path in sorted((ROOT / 'build').glob('*/audit.json')):
        if path.parent == audit_root:
            continue
        prior = read(path)
        if prior.get('schema') == audit['schema'] and str(physical / 'preparation.json') in prior.get('evidence', {}):
            files.tree(path.parent)
            retained = dict(path=str(path), status=prior['status'], sha256=sha(path), unavailable_bound_files=[])
            previous_audits.append(retained)
            for name, item in prior['evidence'].items():
                try:
                    retained_source = files.bound(name, item['sha256'])
                    require(retained_source.stat().st_size == item['bytes'], 'prior audit byte count differs')
                except ValueError:
                    # A corrected checker can supersede an earlier failed audit.
                    # Keep its receipt and disclose unavailable historical bytes.
                    retained['unavailable_bound_files'].append(dict(path=name, sha256=item['sha256']))
    rejected = [retain_rejected(directory, files) for directory in getattr(args, 'rejected_audit_root', ())]
    require(len({item['path'] for item in rejected}) == len(rejected), 'duplicate rejected audit')
    final = physical / 'runs/candidate/final'
    files.tree(final)
    for path in physical.iterdir():
        if path.is_file(): files.add(path)
    files.tree(physical / 'input')
    prepared = read(physical / 'preparation.json')
    declaration = physical / 'input/optimization.json'
    optimization = setup_profile(audit, prepared, read(final/'metrics.json'),
                                 read(declaration) if declaration.exists() else None)
    frozen = {}
    for name in ('flex_core.v', 'flex_loader.v', 'flex_top.v', 'programmable_output.v', 'project.v'):
        relative = 'src/' + name
        digest = hashlib.sha256(subprocess.check_output(['git', 'show', BASELINE + ':' + relative], cwd=ROOT)).hexdigest()
        frozen[relative] = files.add(ROOT / relative, digest)
    netlist = final / 'nl' / (TOP + '.nl.v')
    require(sha(netlist) == audit['sections']['export_identity']['details']['nl']['sha256'],
            'final netlist differs from physical audit')

    precheck_report = getattr(args, 'precheck_report', None)
    if precheck_report is None:
        precheck_report = precheck_root / 'report.json'
        precheck = read(precheck_report)
    else:
        from experiments.hardware_physical.recover_precheck import verify_recovered
        precheck_report = Path(precheck_report).resolve()
        require(not precheck_report.is_relative_to(precheck_root),
                'recovered report must remain separate from original execution evidence')
        precheck = verify_recovered(precheck_root, precheck_report)
        files.add(precheck_report)
        recovery = precheck['recovery']
        files.add(recovery['original_report']['path'], recovery['original_report']['sha256'])
        files.add(recovery['collector']['path'], recovery['collector']['sha256'])
        for name, digest in recovery['proof_files'].items():
            files.add(child(Path(recovery['monitor_directory']), name), digest)
        for pattern in ('recovery-collection-*', 'recovery-guard-tests-*'):
            for directory in sorted(Path(recovery['monitor_directory']).glob(pattern)):
                if directory.is_dir(): files.tree(directory)
    setup = read(precheck_root / 'preparation.json')
    require(precheck.get('schema') == 'buscraft-hardware-official-precheck-result-v1'
            and precheck.get('status') == 'passed' and precheck.get('returncode') == 0
            and setup.get('schema') == 'buscraft-hardware-official-precheck-preparation-v1'
            and setup.get('baseline_commit') == BASELINE and setup.get('clock_mhz') == 40
            and setup.get('physical_run') == str(physical)
            and setup.get('source_commit') == prepared['source_commit'], 'official precheck result is not bound to candidate')
    require(setup.get('optimization_profile', 'default') == optimization['profile'],
            'official precheck optimization profile differs')
    if optimization['profile'] != 'default':
        require(setup.get('physical_optimization_sha256') == sha(declaration)
                and setup['execution_input_sha256'].get('input/optimization.json') == sha(declaration),
                'official precheck optimization declaration is not bound')
        files.add(precheck_root/'input/optimization.json', sha(declaration))
    files.add(precheck_root / 'preparation.json', precheck['preparation_sha256'])
    files.add(physical / 'preparation.json', setup['physical_preparation_sha256'])
    files.add(precheck_root / 'runner.py', setup['runner_sha256'])
    files.bound(ROOT / 'experiments/hardware_physical/precheck.py', setup['runner_sha256'],
                snapshot=precheck_root/'runner.py')
    require(precheck['command'] == setup['command'], 'precheck command differs from preparation')
    require(precheck['environment'] == read(precheck_root / 'environment.json')
            and precheck['environment']['status'] == 'ready', 'precheck environment was not verified')
    for name, digest in setup['official_tool_sha256'].items():
        files.add(child(precheck_root / 'tools', name), digest)
    for name, digest in precheck['artifacts'].items():
        files.add(child(precheck_root, name), digest)
    for name, digest in precheck['input_sha256'].items():
        files.add(name, digest)
        files.add(precheck_root / 'input' / Path(name).name, digest)
    expected_inputs = {str(final / kind / (TOP + '.' + kind)) for kind in ('gds', 'lef')}
    require(set(precheck['input_sha256']) == expected_inputs, 'precheck did not use final GDS and LEF')
    for name, record in precheck['physical_evidence'].items():
        files.add(name, record['sha256'])
        files.add(record['snapshot'], record['sha256'])
    names = verify_xml(precheck_root / 'tools/precheck/reports/results.xml')
    require([item['name'] for item in precheck['checks']] == names, 'precheck report differs from raw XML')
    files.tree(precheck_root)

    routed = replay(replay_root, files, 'mapped-functional', netlist)
    require(routed['frozen_rtl_hashes'] == frozen, 'replay frozen RTL manifest differs')
    comparisons = {}
    for name, kind in [('hardware-extension-rtl-25ns-02', 'rtl-functional'),
                       ('hardware-extension-mapped-40mhz-01', 'mapped-functional')]:
        directory = ROOT / 'build' / name
        prior = replay(directory, files, kind)
        require(prior['application'] == routed['application'], 'routed application totals differ from ' + name)
        for observation in ('responses.csv', 'uart-bits.txt'):
            require(sha(directory / observation) == sha(replay_root / observation),
                    'routed observation differs from ' + name + ': ' + observation)
        comparisons[name] = dict(report_sha256=sha(directory / 'report.json'),
                                 responses_equal=True, uart_trace_equal=True)
    for folder in ('experiments/hardware_physical', 'experiments/hardware_extension'):
        files.tree(ROOT / folder, exclude=('.pyc',))
    for directory in sorted((ROOT / 'build').glob('hardware-physical-*-tests-*')):
        files.tree(directory)
    for directory in sorted((ROOT / 'build').glob('hardware-physical-package-*')):
        receipt = directory / 'receipt.json'
        if receipt.is_file() and read(receipt).get('returncode') != 0:
            files.tree(directory)
    for name in ('LICENSE', 'NOTICE',
                 'experiments/pin_routing/qualify.py', 'experiments/pin_routing/execute.py',
                 'tools/check_physical_reports.py', 'results/hardware_upgrade_20261028.json',
                 'docs/hardware-candidate-40mhz.md', 'docs/hardware-upgrade-exploration.md',
                 'docs/hardware-margin-40mhz.md', 'docs/clock-profile-40mhz-adoption.md',
                 'docs/clock-profile-40mhz-results.md', 'results/clock40_adoption_20261029.json',
                 'docs/hosted-candidate-check.md', 'results/hosted_candidate_20261029.json'):
        files.add(ROOT / name)
    models = [Path(name) for name in routed['source_hashes']
              if Path(name).name == 'sg13cmos5l_stdcell.v']
    require(len(models) == 1, 'missing or ambiguous PDK model source')
    pdk_root = next(parent for parent in models[0].parents if parent.name == 'pdk')
    files.add(pdk_root / 'LICENSE')
    measured = read(final / 'metrics.json')
    baseline_metrics = ROOT / 'results/pin_routing_release_evidence/physical/runs/candidate/final/metrics.json'
    files.add(baseline_metrics)
    previous = read(baseline_metrics)
    area_keys = ('design__instance__count__stdcell', 'design__instance__area__stdcell',
                 'design__instance__utilization__stdcell', 'design__core__area', 'design__die__area')
    corner_metrics = audit['sections']['physical_metrics']['details']['corners']
    minimum_setup, minimum_corner = min((values['timing__setup__ws'], corner)
                                        for corner, values in corner_metrics.items())
    summary = dict(schema='buscraft-hardware-physical-package-v1', status='local_candidate_checks_passed',
        packaged_at_utc=datetime.now(timezone.utc).isoformat(), baseline_commit=BASELINE,
        physical_source_commit=prepared['source_commit'], candidate_core_sha256=CORE,
        production_source_sha256=frozen, baseline_replaced=False, production_changed=False,
        physical_clock_mhz=40, released_clock_hz=20000000,
        core_unit_verification=dict(**routed['core'], clock_period_ns=50,
            clock_basis='Preserved core_tb.v has always #25 clk=~clk; the runner clock option changes the application only.',
            implementation='candidate RTL'),
        routed_application_clock_period_ns=25,
        optimization_profile=optimization['profile'], setup_margin_acceptance=optimization,
        implementation={name: measured[name] for name in area_keys},
        previous_implementation={name: previous[name] for name in area_keys},
        area_comparison_scope='New core at 40 MHz versus frozen core at 20 MHz; this includes both logic and physical optimization changes.',
        physical_metric_checks=28, physical_metrics=audit['sections']['physical_metrics']['details'],
        minimum_setup_slack_ns=minimum_setup, minimum_setup_corner=minimum_corner,
        timing_coverage=audit['timing_coverage'], stage_warnings=audit['stage_warnings'],
        official_prechecks=names, application=routed['application'], comparisons=comparisons,
        prior_audits=previous_audits, rejected_optimization_trials=rejected,
        audited_source_bindings=files.bindings, final_exports=audit['sections']['export_identity']['details'],
        physical_audit_sha256=sha(audit_root / 'audit.json'), precheck_report_sha256=sha(precheck_report),
        precheck_report_recovered='recovery' in precheck,
        precheck_report_path=str(precheck_report),
        replay_report_sha256=sha(replay_root / 'report.json'), limits=[
            'Local pinned tools, nominal extracted RC and three cell PVT corners; not a hosted build.',
            '40 MHz applies to this isolated block candidate with 10 ns I/O budgets, not the released system.',
            f'Minimum modeled setup slack is {minimum_setup:.6f} ns at {minimum_corner}. ' +
            ('The unchanged >=0.5 ns residual setup target passed after the existing 0.25 ns clock uncertainty and 5% derating. '
             if optimization['profile'] != 'default' else
             'This is a narrow residual margin after the existing 0.25 ns clock uncertainty and 5% derating. ') +
            'It does not qualify 40 MHz system operation or promote the released 20 MHz hardware.',
            'Functional routed replay uses no SDF; no board, package, pad or silicon measurements.',
            'The 45 routed application cases use 25 ns; the separate 7428 RTL core unit cases use the original fixed 50 ns testbench.',
            'Fixed-length SPI application fixture has no CS abort recovery.',
            'Passing does not promote the candidate or change the frozen hardware, adapters or release.'])
    manifest = json.dumps(dict(schema='buscraft-evidence-files-v1', files=files.items), indent=2, sort_keys=True).encode() + b'\n'
    # Exclusive creation retains a partial archive if an I/O failure occurs.
    with archive.open('xb') as destination, tarfile.open(fileobj=destination, mode='w:gz') as tar:
        for name, item in sorted(files.items.items()):
            source = Path(item['source'])
            require(sha(source) == item['sha256'], 'source changed before archiving: ' + str(source))
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = item['bytes'], 0o644, 0
            with source.open('rb') as stream: tar.addfile(info, stream)
        info = tarfile.TarInfo('manifest.json')
        info.size, info.mode, info.mtime = len(manifest), 0o644, 0
        tar.addfile(info, io.BytesIO(manifest))
    with tarfile.open(archive, 'r:gz') as tar:
        members = tar.getmembers()
        require(len(members) == len(files.items) + 1 and len({m.name for m in members}) == len(members),
                'archive contains missing or duplicate entries')
        require({m.name for m in members} == set(files.items) | {'manifest.json'}, 'archive contains unexpected entries')
        for member in members:
            require(member.isfile(), 'archive contains a non-file entry')
            stream = tar.extractfile(member)
            if member.name == 'manifest.json':
                require(stream.read() == manifest, 'archived manifest differs')
            else:
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024 * 1024), b''): digest.update(chunk)
                item = files.items[member.name]
                require(digest.hexdigest() == item['sha256'] and member.size == item['bytes'],
                        'archived bytes differ: ' + member.name)
    for item in files.items.values():
        require(sha(item['source']) == item['sha256'], 'evidence changed while archiving: ' + item['source'])
    summary['evidence'] = dict(path=str(archive.relative_to(ROOT)), sha256=sha(archive),
                               bytes=archive.stat().st_size, files=len(files.items),
                               manifest_sha256=hashlib.sha256(manifest).hexdigest(),
                               every_archived_file_verified=True, excluded=['compiled replay .vvp files',
                                   'physical intermediates not bound by the audit or exported in final/'])
    with output.open('x') as stream: json.dump(summary, stream, indent=2, sort_keys=True); stream.write('\n')
    print(json.dumps(dict(status=summary['status'], output=str(output), archive=str(archive), files=len(files.items))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('physical-root', 'audit-root', 'precheck-root', 'replay-root', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--rejected-audit-root', type=Path, action='append', default=[],
                        help='Retain an explicit rejected setup-margin-1ns audit and every bound file')
    parser.add_argument('--source-snapshot-manifest', type=Path, action='append', default=[],
                        help='Hash-bound original-path to historical-source snapshot mapping')
    parser.add_argument('--precheck-report', type=Path,
                        help='Optional additive recovered report, independently revalidated against raw container and check evidence')
    package(parser.parse_args())
