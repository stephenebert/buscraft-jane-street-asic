#!/usr/bin/env python3
"""Run nine source-bound reviewer chapters and an evidence-led walkthrough offline."""
import argparse
import copy
import hashlib
import html
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def snapshot():
    require(not git('status', '--porcelain', '--untracked-files=all').strip(),
            'Reviewer checkout is not clean')
    paths = git('ls-files', '-z').decode().rstrip('\0').split('\0')
    require(paths and all((ROOT/p).is_file() and not (ROOT/p).is_symlink() for p in paths),
            'Tracked inputs must be regular files')
    return {p: sha(ROOT/p) for p in paths}


def contained(base, relative):
    path = base/relative
    require(not Path(relative).is_absolute() and path.resolve().is_relative_to(base.resolve()),
            'Evidence path escapes its directory: '+relative)
    require(path.is_file(), 'Missing evidence: '+str(path))
    return path


def audit_child(directory, sources):
    report = json.loads((directory/'report.json').read_text())
    require(report.get('status') == 'complete', 'Incomplete demonstration: '+directory.name)
    before, after = report['source_hashes'], report['source_hashes_after_run']
    require(before == after, 'Demonstration source changed: '+directory.name)
    for name, digest in before.items():
        require(sources.get(name) == digest, 'Source does not match clean checkout: '+name)
    counts = {}
    for category in ('artifacts', 'child_reports'):
        entries = report[category]
        require(bool(entries), 'Missing artifact manifest: '+category)
        for name, digest in entries.items():
            require(sha(contained(directory, name)) == digest, 'Evidence digest mismatch: '+name)
        counts[category] = len(entries)
    require('index.html' in report['artifacts'], 'Missing completed demonstration page')
    return report, counts


def assess(spi, uart):
    answers = {a['gap_ns']: a['verdict'] for a in spi['answers']}
    require(answers == {150: 'proven_impossible', 300: 'demonstrated_feasible',
                        200: 'unknown', 250: 'unknown'}, 'SPI capability answers changed')
    agreement = spi['agreement']
    require(agreement['cases'] == 8192 and agreement['positive_control_cases'] == 2048
            and agreement['altered_input_control_cases'] == 8,
            'SPI case coverage is incomplete')
    for flag in ('all_model_observations', 'all_whole_transaction_verdicts',
                 'independently_generated_input_waveforms', 'strict_release_before_cs',
                 'altered_write_rejected', 'altered_input_rejected'):
        require(agreement[flag] is True, 'SPI check missing: '+flag)
    require(spi['groups']['wait9_repair']['cases'] == 2048
            and spi['groups']['wait9_repair']['passed'] == 2048,
            'SPI repair does not cover the required matrix')
    require(spi['groups']['mutated_write']['cases'] == 2048
            and spi['groups']['mutated_write']['passed'] < 2048, 'SPI mutation was not detected')
    require(uart['agreement']['cases'] == 51536, 'UART case coverage is incomplete')
    for flag in ('public_observations', 'waveform_events', 'pin_transitions', 'requirement_verdicts'):
        require(uart['agreement'][flag] is True, 'UART check missing: '+flag)
    for flag in ('repair_verified', 'controls_verified', 'baseline_short_start_verified',
                 'shifted_input_rejected', 'analytical_window_fit'):
        require(uart[flag] is True, 'UART acceptance check missing: '+flag)
    for kind, count in (('valid', 24576), ('bad_stop', 768), ('short_start', 32)):
        group = uart['groups']['aligned7_repair'][kind]
        require(group['cases'] == group['passed'] == count, 'UART repair coverage: '+kind)
    control = uart['groups']['mutated_stop_check']
    require(control['valid']['cases'] == control['valid']['passed'] == 16
            and control['bad_stop']['cases'] == 768 and control['bad_stop']['passed'] == 0,
            'UART mutation controls are incomplete')


def assess_eeprom(report, native, trace):
    require(report.get('schema') == 'protocol-eeprom-breakpoint-v1'
            and report.get('status') == 'passed', 'EEPROM run did not pass')
    for flag in ('sources_unchanged', 'drivers_unchanged', 'xml_passed',
                 'exact_case_matrix_passed', 'baseline_comparisons_passed'):
        require(report.get(flag) is True, 'EEPROM check missing: '+flag)
    require(report.get('returncode') == 0 and report.get('timed_out') is False,
            'EEPROM process did not finish successfully')
    controls = {'normal_sleep_old', 'normal_sleep_fixed', 'stuck_busy_fixed',
                'ready_before_read_fixed', 'early_ack_rejected', 'stale_choice_rejected'}
    pairs = {f'paired_{driver}_{model}_{delay}': f'fixed_{driver}_{model}'
             for driver in ('old', 'fixed') for model in ('instant', 'busy')
             for delay in (0, 4096)}
    expected = controls | set(pairs) | set(pairs.values())
    cases = report.get('cases', [])
    require(len(cases) == 18 and {c['id'] for c in cases} == expected,
            'EEPROM case matrix is incomplete or duplicated')
    require(all(c.get('passed') is True for c in cases), 'EEPROM contains a failed case')
    comparisons = [dict(paired=name, fixed=pairs[name], equal=True) for name in sorted(pairs)]
    require(sorted(report.get('comparisons', []), key=lambda r: r['paired']) == comparisons,
            'EEPROM baseline comparisons are incomplete')
    require(len(report['firmware']['words']) == 58, 'EEPROM firmware size changed')
    require(native.get('schema') == 'eeprom-native-source-audit-v1'
            and native.get('status') == 'passed' and native.get('experiment_status') == 'passed',
            'EEPROM native source audit did not pass')
    require(len(native.get('checks', [])) >= 68
            and all(c.get('passed') is True for c in native['checks']),
            'EEPROM native source checks are incomplete')
    require(trace.get('schema') == 'protocol-eeprom-independent-trace-audit-v1'
            and trace.get('status') == 'passed' and trace.get('failures') == [],
            'EEPROM independent trace audit did not pass')
    decoded = trace.get('cases', [])
    require(len(decoded) == 18 and {c['id'] for c in decoded} == expected
            and all(c.get('status') == 'passed' for c in decoded),
            'EEPROM independently decoded matrix is incomplete')
    require(sorted(trace.get('comparisons', []), key=lambda r: r['paired']) == comparisons,
            'EEPROM independently decoded comparisons are incomplete')


def audit_eeprom(directory, sources, revision):
    report_path = directory/'report.json'
    report = json.loads(report_path.read_text())
    require(report['source_revision'] == revision, 'EEPROM revision differs from clean checkout')
    for name, digest in report['source_sha256'].items():
        require(sources.get(name) == digest, 'EEPROM source identity mismatch: '+name)
    require(report['drivers'].get('source_input', {}).get('mode') == 'offline',
            'EEPROM did not use the explicit offline source cache')
    artifacts = report['artifacts']
    require(bool(artifacts), 'EEPROM artifact manifest is empty')
    for name, digest in artifacts.items():
        require(sha(contained(directory, name)) == digest, 'EEPROM evidence digest mismatch: '+name)
    native = json.loads((directory/'native-source-audit.json').read_text())
    trace = json.loads((directory/'trace-audit.json').read_text())
    for audit in (native, trace):
        require(audit['report_sha256'] == sha(report_path), 'EEPROM audit binds a different report')
    require(native['auditor_sha256'] == sources['tools/audit_eeprom_driver_source.py']
            and trace['audit_source_sha256'] == sources['tools/audit_eeprom_breakpoint_traces.py'],
            'EEPROM auditor source identity differs')
    require(native['experiment_source_revision'] == revision and trace['source_revision'] == revision,
            'EEPROM audit revision differs')
    require(trace['artifact_hashes_verified'] == len(artifacts), 'EEPROM trace audit omits artifacts')
    assess_eeprom(report, native, trace)
    require((directory/'index.html').is_file(), 'EEPROM completed viewer is missing')
    # A readable copy of the actual recorded instruction words, not a rebuilt program.
    (directory/'firmware.json').write_text(json.dumps(report['firmware'], indent=2)+'\n')
    return report, dict(artifacts=len(artifacts), native_source_checks=len(native['checks']),
                        independently_decoded_cases=len(trace['cases']), baseline_comparisons=8,
                        supplemental_sha256={name: sha(contained(directory, name)) for name in
                            ('native-source-audit.json', 'trace-audit.json', 'index.html', 'firmware.json')})


def mcp_contract():
    # These modules use only standard-library imports; no simulator starts here.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools.check_mcp23017_effect import INPUTS, workload
    from tools.audit_mcp23017_effect import MUTATIONS
    return INPUTS, workload(), MUTATIONS


def assess_mcp23017(report, audit):
    _, plan, mutations = mcp_contract()
    require(report.get('schema') == 'mcp23017-public-effect-v1'
            and report.get('status') == 'passed' and report.get('process_returncode') == 0,
            'MCP23017 experiment did not complete successfully')
    require(report.get('comparative_advantage_established') is False,
            'MCP23017 report overstates the capable-baseline comparison')
    cases = report.get('cases', [])
    require(len(cases) == 17 and [c['spec'] for c in cases] == plan['cases'],
            'MCP23017 case matrix is incomplete, duplicated or changed')
    checks = report.get('checks', [])
    names = [c['name'] for c in checks]
    require(len(names) == len(set(names)) and all(c.get('passed') is True for c in checks)
            and {'complete_frozen_workload', 'source_unchanged_during_run',
                 'native_artifacts_unchanged', 'simulation_completed'} <= set(names),
            'MCP23017 experiment checks are missing, duplicated or failed')
    require(report['firmware']['word_count'] == len(report['firmware']['words']) == 63,
            'MCP23017 firmware size changed')
    for case in cases:
        spec, final = case['spec'], case['final']
        require(case.get('failure') is None, 'MCP23017 failed case: '+spec['id'])
        if spec.get('control') == 'stale':
            require(case.get('expected_rejection') is True and final is None,
                    'MCP23017 stale effect control was not rejected')
            continue
        require(final is not None and case.get('expected_rejection') is False,
                'MCP23017 incomplete case: '+spec['id'])
        event = spec['event'] == 'event'
        expected_delivery = int(event and not (spec['driver'] == 'old' and
            spec['dump'] == 'dump' and spec['selected'] == 'read_clears_irq'))
        require([final['variant'], final['dump'], final['events'], final['delivered'],
                 final['irq_pending']] == [spec['driver'], int(spec['dump'] == 'dump'),
                 int(event), expected_delivery, int(event and spec['selected'] == 'nonclearing_mock')],
                'MCP23017 native outcome changed: '+spec['id'])
        require(final['lock_held'] == [0, 0, 0]
                and final['lock_acquisitions'] == final['lock_releases'],
                'MCP23017 native lock was not released: '+spec['id'])
    require(audit.get('schema') == 'mcp23017-receipt-adversarial-audit-v1'
            and audit.get('status') == 'passed' and audit.get('originals_unchanged') is True,
            'MCP23017 adversarial audit did not pass')
    positive = audit.get('positive_checks', [])
    positive_names = [c['name'] for c in positive]
    require(bool(positive) and len(positive_names) == len(set(positive_names))
            and all(c.get('passed') is True for c in positive)
            and {'complete_workload', 'completed_original_report',
                 'report_observations_binding', 'input_manifest_binding'} <= set(positive_names),
            'MCP23017 positive audit checks are incomplete or failed')
    results = audit.get('mutations', [])
    require(len(results) == len(mutations) == 16
            and {m['name'] for m in results} == set(mutations),
            'MCP23017 mutation matrix is incomplete or duplicated')
    for mutation in results:
        detector = 'old_read_clears_irq_fixed_0:'+mutations[mutation['name']]
        require(mutation.get('rejected') is True and mutation.get('expected_detector') == detector
                and detector in mutation.get('failed_checks', []),
                'MCP23017 mutation was not rejected by its expected detector: '+mutation['name'])


def audit_mcp23017(directory, audit_directory, sources):
    """Bind the executed child and its audit to this clean checkout and files.

    The child auditor performs semantic and mutation checks. This outer gate
    verifies their provenance, coverage and saved checks without rewriting the
    experiment's pre-viewer artifact manifest.
    """
    inputs, plan, _ = mcp_contract()
    from tools.check_mcp23017_effect import assess as reassess
    from tools.audit_mcp23017_effect import mutate
    report_path = contained(directory, 'report.json')
    report = json.loads(report_path.read_text())
    declared = report['input_sha256']
    require(set(declared) == set(inputs), 'MCP23017 source input manifest is incomplete')
    require(declared == json.loads(contained(directory, 'source_hashes.json').read_text()),
            'MCP23017 source manifests differ')
    for name, digest in declared.items():
        require(sources.get(name) == digest and sha(contained(directory, 'source/'+name)) == digest,
                'MCP23017 source does not match clean checkout: '+name)
    require(json.loads(contained(directory, 'plan.json').read_text()) == plan
            and report['plan_sha256'] == sha(directory/'plan.json'),
            'MCP23017 frozen workload differs from this source')
    rows = json.loads(contained(directory, 'observations.json').read_text())
    require(report['cases'] == rows, 'MCP23017 report differs from observations')
    artifacts = report['artifacts']
    required = {'plan.json', 'source_hashes.json', 'observations.json', 'results.xml',
                'native/manifest.json', 'native/native_debugfs', 'native/LICENSE.GPL-2.0',
                'native/shim.c', 'native/launcher.py'}
    required.update('source/'+name for name in declared)
    required.update(row['trace'] for row in rows)
    require(required <= set(artifacts), 'MCP23017 original artifact manifest is incomplete')
    for name, digest in artifacts.items():
        require(sha(contained(directory, name)) == digest,
                'MCP23017 original artifact digest differs: '+name)
    native = json.loads(contained(directory, 'native/manifest.json').read_text())
    require(native == report['native_manifest'], 'MCP23017 native manifests differ')
    require(native['binary_sha256'] == sha(directory/'native/native_debugfs')
            and native['shim_sha256'] == declared['experiments/mcp23017_debugfs_shim.c']
            == sha(directory/'native/shim.c')
            and native['launcher_sha256'] == declared['experiments/mcp23017_debugfs_source.py']
            == sha(directory/'native/launcher.py'),
            'MCP23017 native program or shim identity differs')
    audit_path = contained(audit_directory, 'audit.json')
    audit = json.loads(audit_path.read_text())
    expected_originals = [report_path, directory/'observations.json']
    expected_originals += [contained(directory, row['trace']) for row in rows]
    require(audit['original_sha256'] == {str(p): sha(p) for p in expected_originals},
            'MCP23017 audit does not bind the complete original receipt')
    code_paths = ('tools/audit_mcp23017_effect.py', 'tools/check_mcp23017_effect.py')
    require(audit['code_sha256'] == {name: sources[name] for name in code_paths},
            'MCP23017 auditor source differs from clean checkout')
    assess_mcp23017(report, audit)
    positive_names = {c['name'] for c in audit['positive_checks']}
    expected_names = {'source_snapshot:'+p for p in declared} | {'current_source:'+p for p in declared}
    expected_names |= {'artifact_hash:'+p for p in artifacts}
    expected_names |= {c['name'] for c in report['checks']} - {
        'complete_frozen_workload', 'source_unchanged_during_run',
        'native_artifacts_unchanged', 'simulation_completed'}
    require(expected_names <= positive_names, 'MCP23017 audit omits source or artifact checks')
    baseline = next(r for r in rows if r['spec']['id'] == 'old_read_clears_irq_fixed_0')
    baseline_trace = json.loads(contained(directory, baseline['trace']).read_text())
    mutation_artifacts = {}
    for mutation in audit['mutations']:
        prefix = 'mutations/'+mutation['name']+'/'
        checks_path = contained(audit_directory, prefix+'checks.json')
        checks = json.loads(checks_path.read_text())
        require(bool(checks) and len({c['name'] for c in checks}) == len(checks)
                and [c['name'] for c in checks if not c['passed']] == mutation['failed_checks'],
                'MCP23017 saved mutation checks differ: '+mutation['name'])
        mutation_rows = json.loads(contained(audit_directory, prefix+'observations.json').read_text())
        require(len(mutation_rows) == 1 and mutation_rows[0]['spec'] == baseline['spec']
                and mutation_rows[0]['trace'] == baseline['trace'],
                'MCP23017 mutation changed the declared workload: '+mutation['name'])
        changed_trace = json.loads(contained(audit_directory, prefix+baseline['trace']).read_text())
        expected_row, expected_trace = copy.deepcopy(baseline), copy.deepcopy(baseline_trace)
        mutate(mutation['name'], expected_row, expected_trace)
        require(mutation_rows == [expected_row] and changed_trace == expected_trace,
                'MCP23017 mutation does not match original evidence and auditor: '+mutation['name'])
        require(checks == reassess(audit_directory/prefix, mutation_rows),
                'MCP23017 saved mutation checks do not match current source: '+mutation['name'])
        for name in (prefix+'checks.json', prefix+'observations.json', prefix+baseline['trace']):
            mutation_artifacts[name] = sha(contained(audit_directory, name))
    require((directory/'index.html').is_file(), 'MCP23017 recorded viewer is missing')
    (directory/'firmware.json').write_text(json.dumps(report['firmware'], indent=2)+'\n')
    clear_delays = []
    for row in rows:
        trace = json.loads(contained(directory, row['trace']).read_text())
        effects = [e for e in trace['effect_edges'] if e['effect']['irq_before']
                   and not e['effect']['irq_after']]
        rises = [e for e in trace['irq_edges'] if e['level'] == 1]
        require(len(effects) == len(rises), 'MCP23017 recorded IRQ clear count differs')
        clear_delays += [edge['cycle']-effect['cycle'] for effect, edge in zip(effects, rises)]
    require(bool(clear_delays) and all(0 <= delay <= 12 for delay in clear_delays),
            'MCP23017 recorded IRQ clear exceeds the declared bound')
    return report, dict(artifacts=len(artifacts), positive_checks=len(audit['positive_checks']),
        mutations=len(audit['mutations']), original_artifact_manifest=artifacts,
        clear_delays_cycles=clear_delays,
        audit_sha256=sha(audit_path), mutation_artifact_sha256=mutation_artifacts,
        supplemental_sha256={name: sha(contained(directory, name)) for name in ('index.html', 'firmware.json')})



def autonomous_contract():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from experiments.mcp23017_autonomous.run import INPUTS
    from experiments.mcp23017_autonomous.audit import PLAN_SHA256
    return INPUTS, PLAN_SHA256


def assess_autonomous(audit, plan):
    require(audit.get('schema') == 'mcp23017-autonomous-independent-audit-v1'
            and audit.get('passed') is True and audit.get('pin_and_native_gate_passed') is True,
            'Autonomous pin/native audit failed')
    results = audit.get('results', [])
    require(audit.get('cases') == len(results) == len(plan['cases']) == 36,
            'Autonomous matrix is incomplete')
    identity = ('id', 'variant', 'condition', 'half_period_clocks', 'phase_ns')
    require([{key: row[key] for key in identity} for row in results] == plan['cases'],
            'Autonomous audited matrix differs from the frozen plan')
    require(audit.get('decoded_register_reads') == sum(r['decoded_reads'] for r in results) == 136,
            'Autonomous read coverage is incomplete')
    require(audit.get('public_pin_rows') == sum(r['pin_rows'] for r in results) > 0,
            'Autonomous pin coverage is incomplete')
    for row in results:
        event, before = row['condition'] != 'no_event', row['condition'] == 'before_handler'
        complete, intermediate = row['variant'] == 'complete_fix', row['variant'] == 'race_fix'
        require([row['delivered'], row['final_irq'], row['final_lock']] ==
                [int(before or (event and complete)), int(event and intermediate and not before),
                 int(intermediate and not before)], 'Autonomous native outcome differs: '+row['id'])
    controls = audit.get('corruption_controls', {})
    require(set(controls) == {'host_mutation', 'wrong_delivery', 'event_outside_intfb',
                             'clock_high_extension', 'missing_irq_clear', 'native_value'}
            and all(c.get('rejected') is True and c.get('reason') for c in controls.values()),
            'Autonomous corruption controls are incomplete')


def audit_autonomous(directory, sources):
    inputs, plan_sha = autonomous_contract()
    audit = json.loads(contained(directory, 'audit.json').read_text())
    plan = json.loads(contained(directory, 'plan.json').read_text())
    declared = json.loads(contained(directory, 'source-manifest.json').read_text())
    require(set(declared) == set(inputs), 'Autonomous source manifest is incomplete')
    for name, digest in declared.items():
        require(sources.get(name) == digest == sha(contained(directory, 'source/'+name)),
                'Autonomous source identity differs: '+name)
    require(sha(directory/'plan.json') == plan_sha == audit['plan_sha256'],
            'Autonomous plan identity differs')
    require(audit['audit_source_sha256'] == sources['experiments/mcp23017_autonomous/audit.py'],
            'Autonomous auditor identity differs')
    required = {'observations.json', 'execution.json', 'finish.json', 'source-manifest.json',
                'plan.json', 'native/manifest.json', 'results.xml', 'simulation.log'}
    required.update('source/'+name for name in inputs)
    for variant in ('old', 'race_fix', 'complete_fix'):
        required.update('native/'+variant+'/'+name for name in
                        ('source.c', 'handler.inc', 'shim.c', 'LICENSE.GPL-2.0', 'NOTICE.txt',
                         'compile.log', 'handler'))
    artifacts = audit['artifacts']
    require(required <= set(artifacts), 'Autonomous artifact manifest is incomplete')
    for name, digest in artifacts.items():
        require(sha(contained(directory, name)) == digest, 'Autonomous evidence digest differs: '+name)
    # Recompute semantics from saved pins and native messages with the independent
    # decoder. The viewer is intentionally added after the original audit.
    from experiments.mcp23017_autonomous.audit import audit as reassess
    repeated = reassess(directory)
    repeated.pop('artifacts')
    saved = dict(audit); saved.pop('artifacts')
    require(repeated == saved, 'Autonomous saved audit disagrees with re-decoded evidence')
    assess_autonomous(audit, plan)
    require((directory/'index.html').is_file(), 'Autonomous waveform viewer is missing')
    return dict(cases=36, decoded_register_reads=136,
                audit_sha256=sha(directory/'audit.json'), artifact_sha256=artifacts,
                viewer_sha256=sha(directory/'index.html'), corruption_controls=6,
                outcomes=audit['results'], source_sha256=declared,
                scope='Fresh autonomous RTL with a separate behavioral peer and unchanged Linux handler excerpts')


def run_autonomous(output, sources, cache, commands):
    inputs, _ = autonomous_contract()
    directory = output/'mcp23017-autonomous'
    directory.mkdir(exist_ok=False)
    declared = {name: sources[name] for name in inputs}
    for name in inputs:
        destination = directory/'source'/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT/name).read_bytes())
    (directory/'source-manifest.json').write_text(json.dumps(declared, indent=2)+'\n')
    (directory/'plan.json').write_bytes((ROOT/'experiments/mcp23017_autonomous/plan.json').read_bytes())
    code = 2
    try:
        commands['mcp23017-autonomous'] = execute('mcp23017-autonomous',
            'experiments/mcp23017_autonomous/run.py', output,
            ['--inside', '--output', directory, '--source-cache', cache])
        code = 0
    finally:
        unchanged = declared == {name: sha(ROOT/name) for name in inputs}
        (directory/'finish.json').write_text(json.dumps(
            dict(returncode=code, sources_unchanged=unchanged), indent=2)+'\n')
    require(unchanged, 'Autonomous sources changed during execution')
    commands['mcp23017-autonomous-audit'] = execute('mcp23017-autonomous-audit',
        'experiments/mcp23017_autonomous/audit.py', output, [directory])
    commands['mcp23017-autonomous-viewer'] = execute('mcp23017-autonomous-viewer',
        'experiments/mcp23017_autonomous/viewer.py', output,
        ['--run', directory, '--output', directory/'index.html'])
    return audit_autonomous(directory, sources)


def audit_robust(directory, sources):
    from experiments.robust_trigger.reviewer import COMMON, NATIVE
    from experiments.robust_trigger.reviewer_audit import audit_native, audit_qualification
    native = json.loads(contained(directory, 'audit.json').read_text())
    qualified = json.loads(contained(directory, 'qualification/audit.json').read_text())
    for child, names in ((directory, NATIVE), (directory/'qualification', COMMON)):
        manifest = json.loads(contained(child, 'source-manifest.json').read_text())
        require(set(manifest) == set(names), 'Recoverable trigger source manifest is incomplete')
        for name, digest in manifest.items():
            require(sources.get(name) == digest == sha(contained(child, 'source/'+name)),
                    'Recoverable trigger source differs from committed checkout: '+name)
    require(qualified == audit_qualification(directory/'qualification'),
            'Recoverable trigger qualification audit differs from saved wires')
    require(native == audit_native(directory),
            'Recoverable trigger native audit differs from saved wires')
    require(qualified['status'] == native['status'] == 'passed'
            and qualified['passed_cases'] == 112 and native['passed_cases'] == 84
            and qualified['failed_cases'] == native['failed_cases'] == 0,
            'Recoverable trigger full matrices did not pass')
    require(native['decoded_register_reads'] == 336
            and native['actual_native_edge_phase_residues_ps'] == {'0':[2], '25000':[25002]},
            'Recoverable trigger native reads or observed phases are incomplete')
    firmware = json.loads(contained(directory, 'qualification-firmware.json').read_text())
    require(len(firmware['mcp']['engines']) == 1
            and len(firmware['mcp']['engines'][0]['words']) == 61,
            'Recoverable trigger loaded image changed')
    viewer = json.loads(contained(directory, 'viewer.json').read_text())
    require(contained(directory, 'index.html').is_file(), 'Recoverable trigger viewer missing')
    from experiments.robust_trigger.viewer import load_evidence
    require(viewer.get('schema') == 'robust-trigger-viewer-receipt-v1'
            and viewer.get('cases') == 84 and viewer.get('plotted_pin_rows') == 38940,
            'Recoverable trigger viewer coverage changed')
    for field, path in [('html_sha256', 'index.html'), ('observations_sha256', 'observations.json'),
                        ('audit_sha256', 'audit.json')]:
        require(viewer.get(field) == sha(directory/path), 'Recoverable trigger viewer binding changed: '+field)
    require(viewer.get('generator_sha256') == sources['experiments/robust_trigger/viewer.py'],
            'Recoverable trigger viewer generator changed')
    payload = json.dumps(load_evidence(directory), separators=(',', ':'), ensure_ascii=True).replace('<', '\\u003c')
    require(viewer.get('embedded_evidence_sha256') == hashlib.sha256(payload.encode()).hexdigest(),
            'Recoverable trigger embedded evidence changed')
    require('<script type="application/json" id="evidence-data">'+payload+'</script>' in (directory/'index.html').read_text(),
            'Recoverable trigger page embeds different evidence')
    return dict(cases=84, qualification_cases=112, decoded_register_reads=336, firmware_words=61,
                audit_sha256=sha(directory/'audit.json'), qualification_audit_sha256=sha(directory/'qualification/audit.json'),
                viewer_sha256=sha(directory/'index.html'), viewer_receipt_sha256=sha(directory/'viewer.json'),
                native_artifact_sha256=native['artifact_sha256'],
                qualification_artifact_sha256=qualified['artifact_sha256'],
                outcomes=native['results'], source_sha256=json.loads((directory/'source-manifest.json').read_text()),
                scope='Fresh 112-case recognition and 84-case native RTL gate; fixed clock phases; isolated prefix then coupled peer')


def run_robust(output, sources, cache, commands):
    directory = output/'robust-trigger'
    commands['robust-trigger'] = execute('robust-trigger', 'experiments/robust_trigger/reviewer.py', output,
        ['--output', directory, '--source-cache', cache])
    return audit_robust(directory, sources)


def audit_release_demo(directory, sources, kind):
    """Require fresh wire/provenance checks and a complete committed-source binding."""
    if kind == 'trigger_repair':
        from experiments.transaction_lifetime.reviewer_audit import audit_release
        schema = 'release-trigger-repair-v1'
    elif kind == 'witness_reduction':
        from experiments.witness_reduction.reviewer_audit import audit_release
        schema = 'release-witness-reduction-v1'
    else:
        raise ValueError('Unknown release demonstration')
    saved = json.loads(contained(directory, 'report.json').read_text())
    require(saved == audit_release(directory), 'Release demo differs from independently audited evidence: '+kind)
    require(saved.get('schema') == schema and saved.get('status') == 'passed',
            'Release demo did not pass: '+kind)
    require(bool(saved.get('source_sha256')), 'Release demo lacks source bindings')
    for name, digest in saved['source_sha256'].items():
        require(sources.get(name) == digest, 'Release demo source differs from committed checkout: '+name)
    artifacts = saved.get('artifact_sha256', {})
    require('index.html' in artifacts and bool(artifacts), 'Release demo lacks audited viewer')
    for name, digest in artifacts.items():
        require(sha(contained(directory, name)) == digest, 'Release artifact changed: '+name)
    if kind == 'trigger_repair':
        require((saved['qualification_cases'], saved['lifetime_cases'], saved['native_cases'], saved['firmware_words'])
                == (112, 24, 84, 64), 'Corrected firmware matrix changed')
    else:
        require(set(saved['algorithms']) == {'ordinary', 'event_priority'}, 'Reduction comparison is incomplete')
        expected_actions = [dict(kind='read', address=32, pointer=14, data=[0]),
                            dict(kind='probe', address=34)]
        for name, algorithm in saved['algorithms'].items():
            require(algorithm['algorithm'] == name and algorithm['status'] == 'accepted'
                    and algorithm['one_minimal'] is True, 'Reduction audit is incomplete: '+name)
            require(algorithm['initial_size']['clocked_bits'] == 81
                    and algorithm['final_size']['clocked_bits'] == 45
                    and algorithm['final_actions'] == expected_actions,
                    'Reduction endpoint differs from the displayed regression: '+name)
            original, repaired = algorithm['final_original'], algorithm['final_repaired']
            require(original['classification'] == 'same_fault' and len(original['event_rises_ps']) == 1
                    and original['event_falls_ps'] == [] and original['final_event'] == 1
                    and original['fault_signature']['address_bit_number'] == 2,
                    'Original minimized regression did not retain the declared event: '+name)
            require(repaired['classification'] == 'pass' and repaired['event_rises_ps'] == []
                    and repaired['event_falls_ps'] == [] and repaired['final_event'] == 0,
                    'Repaired minimized regression is not quiet: '+name)
            require(algorithm['program_identities']['original']['words'] == 61
                    and algorithm['program_identities']['repaired']['words'] == 64,
                    'Reduction firmware sizes differ from the displayed images: '+name)
    return saved


def run_release_demo(output, sources, commands, kind, cache=None):
    name, module = ('trigger-repair', 'transaction_lifetime') if kind == 'trigger_repair' else ('witness-reduction', 'witness_reduction')
    directory = output/name
    arguments = ['--output', directory]
    if cache is not None:
        arguments += ['--source-cache', cache]
    commands[name] = execute(name, 'experiments/'+module+'/reviewer.py', output, arguments)
    return audit_release_demo(directory, sources, kind)


def bind_physical_evidence(output, sources):
    """Bind this release's unchanged physical inputs to the actual hosted pass."""
    path = ROOT/'results/hosted_ci_retry_20261001.json'
    record = json.loads(path.read_text())
    physical = record['physical_audit']['results']
    require(physical['status'] == 'passed', 'Recorded hosted physical audit did not pass')
    inputs = []
    for item in physical['inputs']:
        name, digest = item['path'], item['tested_sha256']
        require(sources.get(name) == digest, 'Physical input changed since the hosted pass: '+name)
        inputs.append(dict(path=name, sha256=digest, matches_tested_input=True))
    binding = dict(schema='release-physical-input-binding-v1', status='matched',
                   tested_commit=physical['tested_commit'], run_url=physical['run_url'],
                   current_revision=git('rev-parse', 'HEAD').decode().strip(),
                   record_sha256=sha(path), inputs=inputs, physical_flow_rerun=False,
                   scope='Matching recorded physical/verification inputs. The separate repair-routed chapter performs fresh current-firmware functional replay; this binding does not rerun physical design.')
    (output/'current-physical-binding.json').write_text(json.dumps(binding, indent=2)+'\n')
    (output/'current-physical-evidence.json').write_bytes(path.read_bytes())
    return binding


def container_audit(output):
    metadata = output.parent
    config = json.loads((metadata/'container-config.json').read_text())[0]
    image = json.loads((metadata/'container-image.json').read_text())[0]
    host = config['HostConfig']
    require(host['NetworkMode'] == 'none', 'Execution network must be disabled')
    require(host['ReadonlyRootfs'] is True, 'Container root must be read-only')
    require('/work/build' in host['Tmpfs'], 'Old build artifacts are not hidden')
    mounts = {m['Destination']: m for m in config['Mounts']}
    require(mounts['/work']['RW'] is False, 'Source mount is writable')
    require(mounts['/work/build/reviewer-output']['RW'] is True, 'Evidence output is not writable')
    require(mounts['/work/build/reviewer-output/source']['RW'] is False,
            'Source alias inside the output mount is writable')
    require(config['Image'] == image['Id'], 'Inspected and executed images differ')
    require(image['Architecture'] == 'arm64' and image['Os'] == 'linux', 'Unexpected runtime platform')
    runtime = Path('/opt/reviewer/runtime-manifest.json')
    require(runtime.read_bytes() == (ROOT/'demo/reviewer/runtime-manifest.json').read_bytes(),
            'Image runtime manifest differs from this source revision')
    require((ROOT/'build/tools/oss-cad-suite').resolve() == Path('/opt/oss-cad-suite'),
            'Simulator path does not resolve to the pinned container suite')
    require(not (ROOT/'.venv').exists(), 'Host virtual environment is visible')
    for name in ('container-config.json', 'container-image.json'):
        (output/name).write_bytes((metadata/name).read_bytes())
    (output/'runtime-manifest.json').write_bytes(runtime.read_bytes())
    installed = Path('/opt/reviewer/installed-versions.json')
    receipt = json.loads(installed.read_text())
    require(receipt['runtime_manifest_sha256'] == sha(runtime),
            'Installed-tool receipt does not match the runtime manifest')
    lock = json.loads(runtime.read_text())
    for package in lock['python_packages']:
        require(importlib.metadata.version(package['name']) == package['version']
                == receipt['python_packages'][package['name']], 'Python runtime package differs: '+package['name'])
    cache = lock['eeprom_driver_sources']
    for name, record in cache['files'].items():
        require(sha(contained(Path(cache['directory']), name)) == record['sha256']
                == receipt['eeprom_source_sha256'][name], 'EEPROM cached source differs: '+name)
    mcp_cache = lock['mcp23017_sources']
    require(mcp_cache['directory'] == '/opt/reviewer/mcp23017-sources'
            and len(mcp_cache['files']) == 6 and 'LICENSE.GPL-2.0' in mcp_cache['files'],
            'MCP23017 offline cache is incomplete')
    require(set(receipt['mcp23017_source_sha256']) == set(mcp_cache['files']),
            'MCP23017 installed source receipt is incomplete')
    for name, record in mcp_cache['files'].items():
        require(sha(contained(Path(mcp_cache['directory']), name)) == record['sha256']
                == receipt['mcp23017_source_sha256'][name], 'MCP23017 cached source differs: '+name)
    autonomous_cache = lock['mcp23017_autonomous_sources']
    from experiments.mcp23017_autonomous.native import SOURCES, LICENSE_HASH
    expected = {record[0]: record[2] for record in SOURCES.values()}
    expected['Linux-GPL-2.0.txt'] = LICENSE_HASH
    require(autonomous_cache['directory'] == '/opt/reviewer/mcp23017-autonomous-sources'
            and {name: record['sha256'] for name, record in autonomous_cache['files'].items()} == expected
            and receipt['mcp23017_autonomous_source_sha256'] == expected,
            'Autonomous offline source cache is incomplete or differs from pinned native sources')
    for name, digest in expected.items():
        require(sha(contained(Path(autonomous_cache['directory']), name)) == digest,
                'Autonomous cached source differs: '+name)
    require(sha(Path('/opt/reviewer/icarus-bin/vvp'))
            == sha(ROOT/'demo/reviewer/vvp-base-python.sh')
            == receipt['eeprom_vvp_launcher_sha256'], 'EEPROM simulator launcher differs')
    (output/'installed-versions.json').write_bytes(installed.read_bytes())
    return dict(image_id=image['Id'], platform='linux/arm64', network='none',
                source_read_only=True, root_read_only=True, prior_builds_hidden=True,
                host_venv_absent=True, suite_path='/opt/oss-cad-suite',
                runtime_manifest_sha256=sha(runtime), eeprom_source_cache=cache['directory'],
                mcp23017_source_cache=mcp_cache['directory'],
                mcp23017_autonomous_source_cache=autonomous_cache['directory'],
                eeprom_icarus_bin='/opt/reviewer/icarus-bin',
                python_packages=receipt['python_packages'])


def execute(label, script, output, arguments=None):
    command = [sys.executable, str(ROOT/script)] + (
        ['--output', str(output/label)] if arguments is None else [str(a) for a in arguments])
    start = time.monotonic()
    log = output/(label+'.log')
    print('Running '+label+'; log: '+str(log), flush=True)
    with log.open('w') as stream:
        process = subprocess.Popen(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            code = process.wait(timeout=1800)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(process.pid, signal.SIGINT)
                process.wait(timeout=10)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            # Exiting PID 1's command also stops independently grouped children;
            # the host wrapper additionally stops the entire container on exit.
            raise
    print(label+' exit '+str(code)+' after %.1f s' % (time.monotonic()-start), flush=True)
    require(code == 0, label+' failed; inspect '+str(log))
    return dict(command=command, exit_code=code, elapsed_seconds=time.monotonic()-start,
                log=log.name, log_sha256=sha(log))


def audit_added_demo(directory, sources, kind):
    """Reconstruct a new chapter from its raw records before accepting its claims."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    if kind == 'recipe_preflight':
        from experiments.recipe_preflight.reviewer_audit import audit_release as audit
    elif kind == 'repair_routed':
        from experiments.repair_routed.audit import audit
    else:
        raise ValueError('Unknown new reviewer chapter')
    saved = json.loads(contained(directory, 'report.json').read_text())
    require(saved == audit(directory), 'New chapter differs from fresh independent audit: '+kind)
    require(saved['status'] == 'passed', 'New chapter failed: '+kind)
    for name, digest in saved['source_sha256'].items():
        require(sources.get(name) == digest, 'New chapter source differs: '+name)
    require('index.html' in saved['artifact_sha256'], 'New chapter lacks bound viewer')
    for name, digest in saved['artifact_sha256'].items():
        require(sha(contained(directory, name)) == digest, 'New chapter artifact differs: '+name)
    if kind == 'recipe_preflight':
        require((saved['qualified_recipes'], saved['negative_controls_rejected'],
                 saved['external_candidate_qualified'], saved['simulated_cases']) == (5, 2, True, 960),
                'Recipe qualification matrix differs')
    else:
        require(saved['cases_executed'] == 480 and saved['repaired_routed_passed'] == 120
                and saved['negative_control_rejected'] > 0 and saved['rtl_routed_traces_identical'] is True,
                'Current-firmware routed replay did not meet the frozen contract')
    return saved


def render(report, output):
    revision = html.escape(report['revision'][:12])
    demos = report['demos']
    mcp = demos['mcp23017']
    old = mcp['outcomes']['old_read_clears_irq_fixed_0']['delivered']
    fixed = mcp['outcomes']['fixed_read_clears_irq_fixed_0']['delivered']
    delay = max(mcp['audit']['clear_delays_cycles']) * 50
    chapters = [
        ('recipe_preflight', 'recipe-preflight', 'Configure a trigger and check it before use',
         'Five recipes, a supplied firmware image, and two deliberately rejected controls: 960 fresh RTL cases.'),
        ('repair_routed', 'repair-routed', 'Replay the repaired program on the routed circuit',
         '120 repaired cases on each implementation, plus the original failing control; 480 executions. Functional cell simulation without SDF.'),
        ('trigger_repair', 'trigger-repair', 'Reproduce a driver race after unrelated traffic',
         'The corrected 64-word program passes 112 recognition, 24 transaction-lifetime and 84 native-handler cases.'),
        ('witness_reduction', 'witness-reduction', 'Keep the firmware bug as a small regression',
         'Two established reduction orders shrink the known failure from 81 to 45 clocked bits, with original-failure and repaired-pass controls.'),
        ('mcp23017_autonomous', 'mcp23017-autonomous', 'Original controls: repeat a missed input on an initially idle bus',
         'No host commands after arming. The ASIC supplies GPIO stimulus; a separate modeled peripheral supplies the I2C replies.'),
        ('mcp23017', 'mcp23017', 'Inspect every interrupt-effect case',
         'Exact historical Linux excerpts, 17 scenarios and 16 deliberately corrupted receipts.'),
        ('eeprom', 'eeprom', 'Check a retry hidden by an instant-ready mock',
         'Historical Zephyr helpers, 18 declared readiness and scheduling scenarios, and time-sensitive host authorization.'),
        ('spi', 'spi', 'SPI timing and bounded capability',
         'Firmware repair, independent observations and a bounded formal argument.'),
        ('uart', 'uart', 'UART reception and malformed frames',
         'Fresh digital reception, independent observations and negative controls.')]
    cards = []
    for key, folder, title, detail in chapters:
        if key in demos or key in ('spi', 'uart'):
            cards.append('<article><h3><a href="'+folder+'/index.html">'+title+'</a></h3><p>'+detail+'</p></article>')
    if 'robust_trigger' in demos:
        cards.append('<article><h3><a href="robust-trigger/index.html">Historical 61-word trigger</a></h3><p>Preserved comparison; superseded by the transaction-lifetime repair.</p></article>')
    walkthrough = ('<a class="button" href="walkthrough/index.html">Play the 108-second walkthrough →</a>'
                   if 'walkthrough' in report else '')
    page = f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>A register read can erase an interrupt, Protocol emulator ASIC</title>
<style>body{{margin:0;background:#f3f5f3;color:#172f31;font:17px/1.6 system-ui,sans-serif}}main{{max-width:1050px;margin:auto;padding:44px 24px}}h1{{font-size:clamp(2.1rem,5vw,3.4rem);line-height:1.08;max-width:850px}}h2{{line-height:1.2}}a{{color:#076a64}}.eyebrow,.small{{font-size:.85rem;color:#496061}}.hero{{padding-bottom:30px}}.button{{display:inline-block;padding:12px 20px;background:#076a64;color:white;border-radius:8px;text-decoration:none;font-weight:700}}.result{{font-size:1.25rem;font-weight:700}}section{{border-top:1px solid #bccfca;padding:26px 0}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:16px}}article,.role{{background:white;padding:20px;border:1px solid #d9e2de;border-radius:10px}}article h3{{font-size:1.04rem;margin:0}}article p{{font-size:.92rem;margin-bottom:0}}code{{overflow-wrap:anywhere}}.limits{{background:#e8eeeb;padding:20px;border-radius:10px}}:focus-visible{{outline:3px solid #bb7000;outline-offset:4px}}</style>
<main><header class="hero"><p class="eyebrow">PROGRAMMABLE PROTOCOL ASIC, PRIVATE REVIEWER RELEASE, {revision}</p>
<h1>The reply is identical.<br>The interrupt is gone.</h1>
<p>A diagnostic register read can silently consume a pending input event. Our MCP23017 demonstration holds the transaction before two device interpretations produce the same byte but different interrupt effects, then continues with the selected behavior.</p>
<p class="result">{old} notifications before the upstream fix → {fixed} afterward</p>
<p>The faithful model exposes the lost event. The published fix excludes the destructive register from the diagnostic dump; the handler can then deliver it. Selecting an inadequate mock is a counterfactual, not a repair.</p>
{walkthrough} <a href="mcp23017/index.html">Open the full recorded experiment</a>
<p class="small">Recorded digital evidence, not live physical control. Ordinary effect-aware callbacks reproduce the same outcomes.</p></header>
<section><h2>What runs on the chip?</h2><div class="grid">
<div class="role"><strong>Programmable ASIC</strong><p>A writable 64 × 16 instruction store and four protocol pins implement timed I/O, waits, branches, capture, a retained hold and continuation. Downloaded programs exercise UART, SPI and bounded I2C workloads.</p></div>
<div class="role"><strong>Host software</strong><p>Device models interpret the observed traffic, compare replies and side effects, and choose the continuation. The chip does not compare models or execute Linux.</p></div>
<div class="role"><strong>Application evidence</strong><p>The 63-word effect program applies the clear within {delay} ns at the declared 20 MHz. Native Linux excerpts use explicit transport and scheduling shims; this is not a complete kernel.</p></div></div></section>
<section><h2>A practical workflow, with inspectable evidence</h2><p>Configure a recipe, qualify its downloaded program against legal traffic and interrupted reads, then keep a failing history as a regression. The release connects that workflow to the exact routed circuit.</p><div class="grid">{''.join(cards)}</div></section>
<section><h2>Reproduce this release</h2><p>From its complete committed checkout, run <code>./demo/reviewer/run.sh --fresh-runtime</code>. The wrapper rebuilds pinned dependencies, then runs offline with read-only source. Each chapter links its raw observations and independent audit.</p>
<ul>
  <li><a href="report.json">Combined report</a></li>
  <li><a href="source-manifest.json">Source hashes</a></li>
  <li><a href="runtime-manifest.json">Pinned runtime</a></li>
  <li><a href="current-physical-binding.json">October physical-input binding</a></li>
  <li><a href="mcp23017-audit/audit.json">Interrupt-effect audit</a></li>
</ul>
<p class="small">Original control evidence:</p>
<ul class="small">
  <li><a href="mcp23017-autonomous/audit.json">audit</a></li>
  <li><a href="mcp23017-autonomous/plan.json">frozen plan</a></li>
  <li><a href="mcp23017-autonomous/observations.json">pin observations</a></li>
</ul></section>
<section class="limits"><h2>What the evidence supports</h2><p>A distinctive application and a reproducible programmable implementation. Existing physical-design checks remain bound to unchanged inputs; this run replays the repaired program on the routed netlist without delay annotation. No board or manufactured silicon has been measured.</p>
<p>Capable ordinary tools matched our demonstrated outcomes. The recipe checker improves our input-to-regression workflow; faster debugging, universal uniqueness and superiority over other projects have not been established.</p></section></main></html>'''
    (output/'index.html').write_text(page)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--hardware-profile', choices=('legacy-v1', 'flex-v2', 'flex-v3'), default='legacy-v1')
    args = parser.parse_args()
    if args.hardware_profile == 'flex-v3':
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from demo.reviewer.routing import run
        return run(args.output)
    if args.hardware_profile == 'flex-v2':
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from demo.reviewer.flex import run
        return run(args.output)
    output = args.output.resolve()
    require(output.is_relative_to(ROOT/'build'), 'Output must be inside the checkout build directory')
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = dict(schema='protocol-reviewer-v7', status='running', commands={}, python=sys.version,
                  platform=platform.platform(), scope='Nine fresh digital chapters, including recipe qualification and current-firmware functional routed replay; evidence-led walkthrough; physical design and SDF timing are not rerun.')
    try:
        report['revision'] = git('rev-parse', 'HEAD').decode().strip()
        sources = snapshot()
        (output/'source-manifest.json').write_text(json.dumps(sources, indent=2)+'\n')
        autonomous_contract()
        report['environment'] = container_audit(output)
        repaired = run_release_demo(output, sources, report['commands'], 'trigger_repair',
            Path(report['environment']['mcp23017_autonomous_source_cache']))
        reduced = run_release_demo(output, sources, report['commands'], 'witness_reduction')
        report['commands']['recipe-preflight'] = execute('recipe-preflight', 'experiments/recipe_preflight/reviewer.py', output, ['--output', output/'recipe-preflight'])
        recipe = audit_added_demo(output/'recipe-preflight', sources, 'recipe_preflight')
        report['commands']['repair-routed'] = execute('repair-routed', 'experiments/repair_routed/run.py', output, ['--physical-inputs', ROOT/'experiments/repair_routed/physical_inputs', '--output', output/'repair-routed'])
        routed = audit_added_demo(output/'repair-routed', sources, 'repair_routed')
        autonomous = run_autonomous(output, sources,
            Path(report['environment']['mcp23017_autonomous_source_cache']), report['commands'])
        eeprom_dir = output/'eeprom'
        report['commands']['eeprom'] = execute('eeprom', 'tools/check_eeprom_breakpoint.py', output,
            ['--output', eeprom_dir, '--driver-source-dir', report['environment']['eeprom_source_cache'],
             '--icarus-bin-dir', report['environment']['eeprom_icarus_bin']])
        for label, script, target in (
            ('eeprom-source-audit', 'tools/audit_eeprom_driver_source.py', 'native-source-audit.json'),
            ('eeprom-trace-audit', 'tools/audit_eeprom_breakpoint_traces.py', 'trace-audit.json'),
            ('eeprom-viewer', 'demo/eeprom-breakpoint/build_page.py', 'index.html')):
            report['commands'][label] = execute(label, script, output,
                ['--report', eeprom_dir/'report.json', '--output', eeprom_dir/target])
        eeprom, eeprom_audit = audit_eeprom(eeprom_dir, sources, report['revision'])
        mcp_dir, mcp_audit_dir = output/'mcp23017', output/'mcp23017-audit'
        mcp_cache = Path(report['environment']['mcp23017_source_cache'])
        report['commands']['mcp23017'] = execute('mcp23017', 'tools/check_mcp23017_effect.py', output,
            ['--source-dir', mcp_cache, '--license', mcp_cache/'LICENSE.GPL-2.0',
             '--icarus-bin', '/opt/reviewer/icarus-bin', '--output', mcp_dir])
        report['commands']['mcp23017-audit'] = execute('mcp23017-audit', 'tools/audit_mcp23017_effect.py', output,
            ['--experiment', mcp_dir, '--output', mcp_audit_dir])
        report['commands']['mcp23017-viewer'] = execute('mcp23017-viewer', 'demo/mcp23017-effect/build_page.py', output,
            ['--experiment', mcp_dir, '--audit', mcp_audit_dir/'audit.json', '--output', mcp_dir/'index.html'])
        mcp, mcp_audit = audit_mcp23017(mcp_dir, mcp_audit_dir, sources)
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from demo.judge_walkthrough.build_page import generate, audit as audit_walkthrough
        report['walkthrough'] = generate(output/'walkthrough', mcp_dir)
        require(report['walkthrough'] == audit_walkthrough(output/'walkthrough', mcp_dir), 'Walkthrough differs from independently validated evidence')
        report['commands']['spi'] = execute('spi', 'demo/capability/run.py', output)
        report['commands']['uart'] = execute('uart', 'demo/uart-ft232r/run.py', output)
        spi, spi_audit = audit_child(output/'spi', sources)
        uart, uart_audit = audit_child(output/'uart', sources)
        assess(spi, uart)
        proof = json.loads((output/'spi/proof/report.json').read_text())
        require(proof['status'] == 'verified' and proof['bound_verified'] is True
                and proof['control_verified'] is True, 'Formal bound or control is unverified')
        report['demos'] = dict(recipe_preflight=recipe, repair_routed=routed, trigger_repair=repaired, witness_reduction=reduced, mcp23017_autonomous=autonomous, mcp23017=dict(report_sha256=sha(mcp_dir/'report.json'), audit=mcp_audit,
                                            cases=len(mcp['cases']), firmware_words=mcp['firmware']['word_count'],
                                            outcomes={c['spec']['id']: c['final'] for c in mcp['cases']}),
                              eeprom=dict(report_sha256=sha(eeprom_dir/'report.json'), audit=eeprom_audit,
                                          cases=len(eeprom['cases']), firmware_words=len(eeprom['firmware']['words']),
                                          outcomes={c['id']: c['driver_final'] for c in eeprom['cases']
                                                    if c['id'].startswith('fixed_')},
                                          comparisons=eeprom['comparisons']),
                              spi=dict(report_sha256=sha(output/'spi/report.json'), audit=spi_audit,
                                      groups=spi['groups'], answers=spi['answers'], agreement=spi['agreement']),
                              uart=dict(report_sha256=sha(output/'uart/report.json'), audit=uart_audit,
                                        groups=uart['groups'], agreement=uart['agreement']))
        require(snapshot() == sources, 'Tracked source changed during execution')
        report['sources_unchanged'] = True
        report['current_physical_binding'] = bind_physical_evidence(output, sources)
        (output/'physical-evidence.json').write_bytes((ROOT/'results/physical_closure_ci.json').read_bytes())
        report['historical_physical_evidence'] = dict(source='results/physical_closure_ci.json',
                                                    sha256=sha(output/'physical-evidence.json'), rerun=False)
        render(report, output)
        report['status'] = 'complete'
    except (Exception, KeyboardInterrupt) as error:
        report.update(status='error', error=type(error).__name__+': '+str(error))
        print(report['error'], file=sys.stderr, flush=True)
        return 2
    finally:
        report['elapsed_seconds'] = time.monotonic()-started
        report['artifacts'] = {str(p.relative_to(output)):sha(p) for p in sorted(output.iterdir())
                               if p.is_file() and p.name != 'report.json'}
        (output/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print('Complete: '+str(output/'index.html'), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
