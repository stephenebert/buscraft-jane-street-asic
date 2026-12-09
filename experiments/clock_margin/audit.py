#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit saved 30/25 ns observations against the frozen 50/20 ns evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text())


def coverage(text):
    """Ignore timing-path values; retain annotation identities and constraint warnings."""
    text = re.sub(r'^%OL_METRIC.*\n', '', text, flags=re.M)
    annotation = text.split('report_parasitic_annotation -report_unannotated', 1)[1].split('max slew violation count', 1)[0].strip()
    checks = text.rsplit('check_setup -verbose -unconstrained_endpoints -multiple_clock -no_clock -no_input_delay -loops -generated_clocks', 1)[1].strip()
    return annotation, checks


def audit(run, reference):
    record = load(run/'result.json')
    assert record['schema'] == 'clock-margin-run-v1' and record['status'] == 'executed'
    planfile = run/'source/experiments/clock_margin/plan.json'
    plan = load(planfile)
    assert sha(planfile) == record['plan_sha256']
    assert sha(planfile) == (planfile.with_name('plan.sha256')).read_text().strip()
    assert record['reference_archive_sha256'] == plan['reference_archive_sha256']
    assert sha(run/'source-manifest.json') == record['source_manifest_sha256']
    for name, digest in load(run/'source-manifest.json').items():
        assert sha(run/'source'/name) == digest, name
    assert sha(run/'runtime.json') == record['runtime_sha256']
    assert load(run/'runtime.json') == load(reference/'runtime/identity.json')
    expected = {(p, c) for p in plan['periods_ns'] for c in plan['corners']}
    assert {(j['period_ns'], j['corner']) for j in record['jobs']} == expected
    assert len(record['jobs']) == 6
    predictions = {(p['period_ns'], p['corner']): p for p in plan['predictions']}
    rows, discrepancies = [], []
    for job in record['jobs']:
        period, corner = job['period_ns'], job['corner']
        folder = run/f'period-{period}'/corner
        control = reference/'period-50'/corner
        assert job['returncode'] == 0 and not job['timeout'] and job['complete'] and not job['warnings']
        for key, name in [('log_sha256', 'sta.log'), ('script_sha256', 'run.tcl'), ('env_sha256', 'env.tcl')]:
            assert sha(folder/name) == job[key]
        log = (folder/'sta.log').read_text()
        assert 'CLOCK_ENVELOPE_COMPLETE' in log
        parsed = {key: float(value) for key, value in re.findall(r'^%OL_METRIC_[FI] (\S+) (\S+)$', log, re.M)}
        assert parsed == job['metrics']
        # Every retained split report must agree with the raw solver output.
        for name, body in re.findall(r'%OL_CREATE_REPORT (\S+)\n(.*?)%OL_END_REPORT', log, re.S):
            assert (folder/name).read_text() == body
        original = (control/'env.tcl').read_text()
        needle = '\nset ::env(CLOCK_PERIOD) 50\nset ::env(IO_DELAY_CONSTRAINT) 20.0\n'
        assert original.count(needle) == 1
        assert (folder/'env.tcl').read_text() == original.replace(needle, f'\nset ::env(CLOCK_PERIOD) {period}\nset ::env(IO_DELAY_CONSTRAINT) {1000 / period}\n')
        assert (folder/'run.tcl').read_text() == (control/'run.tcl').read_text().replace('/work/period-50/', f'/work/period-{period}/')
        effective = (folder/'effective.sdc').read_text()
        previous = (control/'effective.sdc').read_text()
        normalize = lambda text: re.sub(r'-period \d+\.\d+', '-period PERIOD', text)
        assert normalize(effective) == normalize(previous), 'An effective constraint besides period changed'
        clocks = re.findall(r'^create_clock .*$', effective, re.M)
        assert len(clocks) == 1 and f'-period {period:.4f}' in clocks[0]
        assert len(re.findall(r'^set_input_delay 10\.0000 ', effective, re.M)) == 18
        assert len(re.findall(r'^set_output_delay 10\.0000 ', effective, re.M)) == 24
        assert len(re.findall(r'^set_load -pin_load 0\.0060 ', effective, re.M)) == 24
        metric = lambda key: parsed[key+'__corner:'+corner]
        setup, hold = metric('timing__setup__ws'), metric('timing__hold__ws')
        internal = (folder/'explicit-register-paths.rpt').read_text()
        paths = [s for s in re.split(r'(?=^Startpoint:)', internal, flags=re.M) if s.startswith('Startpoint:')]
        assert len(paths) == 3
        for path in paths:
            assert all('rising edge-triggered flip-flop clocked by clk' in line for line in path.splitlines()[:2])
        register_slack = min(float(re.search(r'([\d.-]+)\s+slack \(', path)[1]) for path in paths)
        electrical = {name: int(metric('design__'+name+'_violation__count')) for name in ('max_slew', 'max_cap', 'max_fanout')}
        same_coverage = coverage((folder/'checks.rpt').read_text()) == coverage((control/'checks.rpt').read_text())
        no_unpropagated = not (folder/'unpropagated.rpt').read_text().strip()
        row = {'period_ns': period, 'corner': corner, 'setup_worst_slack_ns': setup,
               'hold_worst_slack_ns': hold, 'explicit_register_setup_slack_ns': register_slack,
               'setup_violating_endpoints': int(metric('timing__setup_vio__count')),
               'hold_violating_endpoints': int(metric('timing__hold_vio__count')),
               'electrical_violations': electrical, 'same_annotation_and_constraint_coverage': same_coverage,
               'all_clocks_propagated': no_unpropagated}
        row['meets_recorded_static_constraints'] = setup >= 0 and hold >= 0 and row['setup_violating_endpoints'] == row['hold_violating_endpoints'] == 0 and not any(electrical.values()) and same_coverage and no_unpropagated
        prediction = predictions[period, corner]
        row['prediction_errors_ns'] = {name: row[name]-prediction[name] for name in ('setup_worst_slack_ns', 'hold_worst_slack_ns', 'explicit_register_setup_slack_ns')}
        for name, delta in row['prediction_errors_ns'].items():
            if abs(delta) > plan['prediction_tolerance_ns']:
                discrepancies.append({'period_ns': period, 'corner': corner, 'metric': name, 'predicted': prediction[name], 'observed': row[name], 'difference_ns': delta})
        rows.append(row)
    return {'schema': 'clock-margin-audit-v1', 'status': 'completed', 'new_sta_jobs': 6,
            'periods_meet_recorded_static_constraints': {str(p): all(r['meets_recorded_static_constraints'] for r in rows if r['period_ns'] == p) for p in plan['periods_ns']},
            'predictions_match_within_tolerance': not discrepancies,
            'prediction_tolerance_ns': plan['prediction_tolerance_ns'], 'prediction_discrepancies': discrepancies,
            'rows': rows, 'reference_rows': load(reference/'audit.json')['rows'],
            'reference_archive_sha256': plan['reference_archive_sha256'],
            'run_result_sha256': sha(run/'result.json'), 'audit_sha256': sha(Path(__file__)),
            'scope': 'Existing routed block static re-analysis; supported release remains 20 MHz, with no higher-frequency qualification or Fmax claim'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('--reference', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    result = audit(args.run.resolve(), args.reference.resolve())
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True)+'\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
