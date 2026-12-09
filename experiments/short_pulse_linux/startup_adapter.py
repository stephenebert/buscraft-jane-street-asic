# SPDX-License-Identifier: Apache-2.0
"""Post-execution repair of one overstrict startup-OE observer assertion.

The frozen observer, plan, programs, simulator and evidence remain unchanged.
Only the exact assertion below is replaced in an in-memory copy. This adapter
requires the original full-matrix audit failure and records both identities.
"""
import argparse
import copy
from contextlib import contextmanager
import hashlib
import importlib
import json
from pathlib import Path
import sys

from experiments.short_pulse_linux import audit as frozen

ORIGINAL_SHA256 = 'bb6328c0a04f2525c867329839c799cfc7fbfdafe361c4c5f62c5545481f1f1b'
ORIGINAL_ERROR = 'armed event output released; falling edge must be actively driven'
OLD_ASSERTION = """    require(all(r['uio_oe'] & (1 << mapping[2]) for r in rows if r['armed']),
            'armed event output released; falling edge must be actively driven')
"""
NEW_ASSERTION = """    require(image[:2] == [0x1000, 0xb004], 'startup bound requires frozen OUT 0 then DIR 4 prologue')
    startup_rows = [r for r in rows if r['t_ps'] >= obs['arm_completed_ps']]
    event_enable = next((r for r in startup_rows if r['uio_oe'] & (1 << mapping[2])), None)
    require(event_enable is not None, 'event output never enabled after START')
    require(event_enable['t_ps'] - obs['arm_completed_ps'] <= 2 * obs['core_period_ps'] + 2,
            'event DIR later than two startup clocks plus recorder settle')
    require(all(r['gpa0'] == 0 for r in startup_rows if r['t_ps'] <= event_enable['t_ps']),
            'event occurred during startup prologue')
    require(all(r['uio_oe'] & (1 << mapping[2]) for r in rows if r['t_ps'] >= event_enable['t_ps']),
            'event output released after initial DIR')
"""
ORIGINAL_OBSERVER = frozen.audit_observations


def repaired_observer():
    path = Path(frozen.__file__)
    frozen.require(frozen.sha(path) == ORIGINAL_SHA256, 'original auditor hash differs from exact supported version')
    source = path.read_text()
    frozen.require(source.count(OLD_ASSERTION) == 1, 'exact startup assertion not found once')
    changed = source.replace(OLD_ASSERTION, NEW_ASSERTION, 1)
    namespace = {'__name__': 'short_pulse_post_execution_startup_repair', '__file__': str(path)}
    exec(compile(changed, str(Path(__file__))+'::one-assertion-patch', 'exec'), namespace)
    return namespace['audit_observations'], hashlib.sha256(changed.encode()).hexdigest()


def startup_measurement(obs):
    first = next(row for row in obs['pin_rows']
                 if row['t_ps'] >= obs['arm_completed_ps'] and row['uio_oe'] & 2)
    return dict(arm_completed_ps=obs['arm_completed_ps'], first_event_oe_ps=first['t_ps'],
                startup_latency_ps=first['t_ps']-obs['arm_completed_ps'], maximum_latency_ps=100002,
                initial_undriven_low_rows=sum(row['t_ps'] >= obs['arm_completed_ps'] and
                    row['t_ps'] < first['t_ps'] for row in obs['pin_rows']))


@contextmanager
def adapted():
    frozen.require(frozen.audit_observations is ORIGINAL_OBSERVER, 'nested or changed original observer')
    observer, patched_sha = repaired_observer()
    def observed(*args, **kwargs):
        result = observer(*args, **kwargs)
        obs = args[0] if args else kwargs['obs']
        result['startup_output_enable'] = startup_measurement(obs)
        return result
    frozen.audit_observations = observed
    try:
        yield observed, patched_sha
    finally:
        frozen.audit_observations = ORIGINAL_OBSERVER


def validate_original(directory, report_path):
    directory = Path(directory); report_path = Path(report_path)
    original = frozen.read(report_path)
    frozen.require(original['status'] == 'qualification_failed', 'original failed full-matrix audit must be retained')
    frozen.require(original['plan_sha256'] == frozen.sha(directory/'plan.json') and
                   original['source_manifest_sha256'] == frozen.sha(directory/'source-manifest.json'),
                   'original failure belongs to different plan/source inputs')
    manifest = frozen.read(directory/'source-manifest.json')
    frozen.require(manifest['experiments/short_pulse_linux/audit.py'] == ORIGINAL_SHA256,
                   'run was not frozen with supported original auditor')
    failures = original['qualification_failures']
    frozen.require(failures and all(item['error'] == ORIGINAL_ERROR for item in failures),
                   'original audit has failures outside the exact startup assertion')
    suite = frozen.read(directory/'execution-summary.json')
    names = {case['variant']+'-'+case['case_id'] for case in suite['cases']}
    failed_names = {item['case'] for item in failures}
    passed_names = {item['variant']+'-'+item['case_id'] for item in original['cases']}
    frozen.require(len(failures) == len(failed_names) and not failed_names & passed_names and
                   failed_names | passed_names == names and len(names) == 20,
                   'original full audit inventory incomplete')
    return original


def audit(directory, original_report):
    directory = Path(directory); original_report = Path(original_report)
    original = validate_original(directory, original_report)
    original_sha = frozen.sha(original_report)
    with adapted() as (_, patched_sha):
        report = frozen.audit(directory)
    frozen.require(frozen.sha(original_report) == original_sha, 'original failure report changed')
    report['post_execution_auditor_repair'] = dict(
        reason='START acknowledgement can precede firmware execution of DIR; original observer incorrectly required event OE immediately at arm completion.',
        original_auditor_sha256=ORIGINAL_SHA256,
        original_full_audit_sha256=original_sha,
        original_full_audit_status=original['status'],
        original_failure_count=len(original['qualification_failures']),
        adapter_sha256=frozen.sha(Path(__file__)),
        executed_in_memory_auditor_sha256=patched_sha,
        exact_original_assertion=OLD_ASSERTION,
        exact_replacement_assertion=NEW_ASSERTION,
        source_derived_bound='flex_core START resets execution; next two instruction edges execute OUT 0 then DIR 4. Require enable no later than two 50ns core cycles plus the recorder 2ps settle after arm_completed. Initial observed input remains low; thereafter OE remains asserted through both pulse edges and trace endpoint.',
        declared_after_first_observation=True,
        modified_files_in_frozen_run=[],
        predictions_changed=False,
        simulation_rerun=False,
        scope='Observer startup contract correction only; any unrelated audit failure remains a failure.')
    return report


def controls(directory, original_report):
    directory = Path(directory)
    baseline = audit(directory, original_report)
    frozen.require(baseline['status'] == 'qualified', 'startup controls require repaired full audit to qualify')
    tests = importlib.import_module('experiments.short_pulse_linux.test_audit')
    frozen_tests = tests.audit_observations
    with adapted() as (observer, _):
        tests.audit_observations = observer
        try:
            report = tests.run(directory)
        finally:
            tests.audit_observations = frozen_tests
    spec = next(s for s in frozen.read(directory/'plan.json')['cases']
                if s['delay_clocks'] == 200 and s['pulse_width_clocks'] == 1000)
    case = directory/('old-'+spec['id'])
    obs = frozen.read(case/'wire/observations.json')
    isolated = frozen.read(case/'wire/uart-isolated.json')
    console = (case/'console.log').read_text()
    extra = []
    with adapted() as (observer, _):
        def reject(name, changed):
            try: observer(changed, 'old', spec, console, isolated)
            except (ValueError, KeyError, IndexError, TypeError) as error:
                extra.append(dict(name=name, rejected=True, reason=str(error)))
            else: raise AssertionError('startup corruption accepted: '+name)
        changed = copy.deepcopy(obs)
        # Remove the first real DIR observation without changing the input.
        # The next enabled row is then outside the fixed two-clock allowance.
        for row in changed['pin_rows']:
            if obs['arm_completed_ps'] <= row['t_ps'] <= obs['arm_completed_ps']+100002:
                row['uio_oe'] &= ~2; row['output_mask'] &= ~4
        reject('delay initial event DIR beyond two startup clocks', changed)
        changed = copy.deepcopy(obs)
        first = next(row for row in changed['pin_rows'] if row['t_ps'] >= obs['arm_completed_ps'] and row['uio_oe'] & 2)
        row = next(row for row in changed['pin_rows'] if row['t_ps'] > first['t_ps'])
        row['uio_oe'] &= ~2; row['output_mask'] &= ~4
        reject('drop event OE after first valid DIR but before pulse', changed)
        changed = copy.deepcopy(obs)
        row = next(row for row in changed['pin_rows'] if row['t_ps'] >= obs['arm_completed_ps'])
        row['gpa0'] = row['event'] = 1; row['uio_in'] |= 2
        reject('introduce input pulse while startup output remains disabled', changed)
    report['post_execution_startup_controls'] = extra
    report['negative_controls'].extend(extra); report['rejected_count'] += len(extra)
    report['post_execution_auditor_repair'] = baseline['post_execution_auditor_repair']
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--original-report', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--controls', action='store_true')
    args = parser.parse_args(); frozen.require(not args.output.exists(), 'refusing existing adapter report')
    report = (controls if args.controls else audit)(args.directory, args.original_report)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({key:report[key] for key in ('status', 'qualification_failures', 'prediction_discrepancies', 'rejected_count') if key in report}))
    if report['status'] not in ('qualified', 'passed'): sys.exit(1)
