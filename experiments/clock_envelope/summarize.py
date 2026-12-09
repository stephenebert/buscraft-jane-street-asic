#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check retained run identities and compare 50 ns control with 20 ns candidate."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    run = args.run.resolve()
    record = json.loads((run / 'result.json').read_text())
    assert record['status'] == 'executed'
    assert sha(run / 'input-manifest.json') == record['input_manifest_sha256']
    assert sha(run / 'runtime/identity.json') == record['runtime_identity_sha256']
    for name, item in json.loads((run / 'input-manifest.json').read_text()).items():
        assert sha(run / 'input' / name) == item['sha256'], name
    baseline = {}
    rows = []
    for job in record['jobs']:
        period, corner = job['period_ns'], job['corner']
        folder = run / f'period-{period}' / corner
        assert job['returncode'] == 0 and not job['timeout'] and job['complete'] and not job['warnings']
        for field, file in [('log_sha256', 'sta.log'), ('script_sha256', 'run.tcl'), ('env_sha256', 'env.tcl')]:
            assert sha(folder / file) == job[field]
        log = (folder / 'sta.log').read_text()
        metrics = {key: float(value) for key, value in re.findall(r'^%OL_METRIC_[FI] (\S+) (\S+)$', log, re.M)}
        assert metrics == job['metrics']
        def metric(name):
            return metrics[name + '__corner:' + corner]
        setup, hold = metric('timing__setup__ws'), metric('timing__hold__ws')
        internal = (folder / 'explicit-register-paths.rpt').read_text()
        paths = re.split(r'(?=^Startpoint:)', internal, flags=re.M)
        paths = [path for path in paths if path.startswith('Startpoint:')]
        assert len(paths) == 3
        for path in paths:
            assert 'rising edge-triggered flip-flop clocked by clk' in path.splitlines()[0]
            assert 'rising edge-triggered flip-flop clocked by clk' in path.splitlines()[1]
        slacks = [float(re.search(r'([\d.-]+)\s+slack \(', path)[1]) for path in paths]
        assert slacks == sorted(slacks)
        effective = (folder / 'effective.sdc').read_text()
        clocks = re.findall(r'^create_clock .*$', effective, re.M)
        assert len(clocks) == 1 and f'-period {period:.4f}' in clocks[0]
        assert len(re.findall(r'^set_input_delay 10\.0000 ', effective, re.M)) == 18
        assert len(re.findall(r'^set_output_delay 10\.0000 ', effective, re.M)) == 24
        assert len(re.findall(r'^set_load -pin_load 0\.0060 ', effective, re.M)) == 24
        assert 'set_timing_derate -early 0.9500' in effective
        assert 'set_timing_derate -late 1.0500' in effective
        assert 'set_clock_uncertainty 0.2500 clk' in effective
        assert 'set_propagated_clock [get_clocks {clk}]' in effective
        assert not (folder / 'unpropagated.rpt').read_text().strip()
        for count in ['design__max_slew_violation__count', 'design__max_fanout_violation__count', 'design__max_cap_violation__count']:
            assert metric(count) == 0
        normalized = re.sub(r'-period \d+\.\d+', '-period PERIOD', effective)
        if period == 50:
            for report, observed in [('ws.max.rpt', setup), ('ws.min.rpt', hold)]:
                old = (run / 'input' / corner / ('original-' + report)).read_text()
                expected = float(re.search(re.escape(corner) + r': ([\d.eE+-]+)', old)[1])
                assert abs(expected - observed) < 0.0001
            original_checks = (run / 'input' / corner / 'original-checks.rpt').read_text()
            # LibreLane removes metric markers when splitting its own reports.
            replay_checks = re.sub(r'^%OL_METRIC.*\n', '', (folder / 'checks.rpt').read_text(), flags=re.M)
            assert replay_checks.strip() == original_checks.strip()
            baseline[corner] = normalized
            assert setup >= 0 and hold >= 0
        else:
            assert normalized == baseline[corner], 'A constraint besides period changed'
        max_report = (folder / 'max.rpt').read_text()
        starts = re.findall(r'^Startpoint: (.*)$', max_report, re.M)
        row = {'period_ns': period, 'corner': corner, 'setup_worst_slack_ns': setup,
               'hold_worst_slack_ns': hold, 'explicit_register_setup_slack_ns': slacks[0],
               'flow_register_setup_summary_ns': metric('timing__setup_r2r__ws'),
               'setup_violating_endpoints': int(metric('timing__setup_vio__count')),
               'hold_violating_endpoints': int(metric('timing__hold_vio__count')),
               'listed_worst_setup_paths': len(starts),
               'listed_setup_paths_starting_at_input': sum('(input port clocked by clk)' in s for s in starts),
               'timing_closed_under_recorded_constraints': setup >= 0 and hold >= 0}
        rows.append(row)
    assert len(baseline) == 3 and len(rows) == 6
    result = {'schema': 'clock-envelope-audit-v1', 'status': 'completed',
              'baseline_reproduced': True, 'candidate_20ns_closed': all(r['timing_closed_under_recorded_constraints'] for r in rows if r['period_ns'] == 20),
              'only_effective_constraint_change': 'Clock period 50 ns to 20 ns',
              'rows': rows, 'run_result_sha256': sha(run / 'result.json'),
              'runner_sha256': sha(run / 'input/run.py'), 'audit_sha256': sha(Path(__file__)),
              'interpretation': 'Retain 20 MHz qualification. Faster static candidate is not a new release or rated Fmax.'}
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
