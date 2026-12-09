# SPDX-License-Identifier: Apache-2.0
"""Re-audit the recorded latency study and summarize matched comparisons."""
import argparse
import json
from pathlib import Path

from .audit import audit, sha

ROOT = Path(__file__).resolve().parents[2]


def summarize(base):
    before = json.loads((base/'before.json').read_text())
    for name, digest in before['inputs_sha256'].items():
        assert sha(ROOT/name) == digest, 'Predeclared plan or production input changed: '+name
    negative = json.loads((base/'negative-controls/summary.json').read_text())
    assert negative['passed'] and negative['unmodified_source_passed_before_and_after']
    assert negative['optimized_python_rejected']
    assert len(negative['controls']) == 3 and all(c['rejected'] for c in negative['controls'])

    runs, reports, captures = {}, {}, []
    for folder in sorted(base.iterdir()):
        if not (folder/'execution.json').is_file():
            continue
        report = audit(folder)
        path = folder/'audit.json'
        if path.exists() and not json.loads(path.read_text()).get('passed'):
            raise ValueError('Preserve the failed audit before replacement: '+str(path))
        path.write_text(json.dumps(report, indent=2)+'\n')
        assert report['auditor_sha256'] == negative['auditor_sha256']
        source = json.loads((folder/'sources.json').read_text())
        for name, digest in before['inputs_sha256'].items():
            if name != 'docs/controller-latency-plan.md':
                assert source[name] == digest
        captures.append({n: source[n] for n in (
            'experiments/controller_latency/client.py',
            'experiments/controller_latency/bench.py',
            'experiments/controller_latency/run.py')})
        runs[folder.name] = dict(runtime=report['runtime'], settings=report['settings'],
            cases=len(report['cases']), evidence_sha256={p.name: sha(p) for p in
                sorted(folder.iterdir()) if p.is_file() and p.suffix in ('.json', '.xml', '.log')})
        reports[folder.name] = report
    assert len(runs) == 14 and all(c == captures[0] for c in captures)
    assert sum(r['cases'] for r in runs.values()) == 30

    # CPython and MicroPython must agree on modeled time, not host wall time.
    for suffix in ('baseline', 'shorter'):
        cp, mp = (reports[r+'-'+suffix]['cases'] for r in ('cpython', 'micropython'))
        assert [c['name'] for c in cp] == [c['name'] for c in mp]
        for a, b in zip(cp, mp):
            for key in ('startup', 'routes', 'peer_setup', 'upload', 'arm', 'cold_to_armed'):
                if key in a:
                    assert {k: v for k, v in a[key].items() if k != 'wall_ns'} == {
                        k: v for k, v in b[key].items() if k != 'wall_ns'}

    def comparison(a, b):
        return dict(baseline_us=a/1000, candidate_us=b/1000,
                    saved_us=(a-b)/1000, reduction_percent=100*(a-b)/a)

    nominal = []
    for a, b in zip(reports['micropython-baseline']['cases'], reports['micropython-shorter']['cases']):
        row = dict(name=a['name'], words=a['words'],
                   upload=comparison(a['upload']['modeled_ns'], b['upload']['modeled_ns']))
        for key in ('arm', 'cold_to_armed'):
            if key in a:
                row[key] = comparison(a[key]['modeled_ns'], b[key]['modeled_ns'])
        if 'arm' in a:
            row['post_startup_setup_to_arm'] = comparison(
                a['cold_to_armed']['modeled_ns']-a['startup']['modeled_ns'],
                b['cold_to_armed']['modeled_ns']-b['startup']['modeled_ns'])
        nominal.append(row)
    matrix = {}
    for report in reports.values():
        if report['runtime'] == 'micropython':
            s = report['settings']
            assert s['host_wait_us'] == 0
            key = (s['api_cost_ns'], s['initial_phase_ns'], s['wait_floor_us'])
            assert key not in matrix
            matrix[key] = next(c for c in report['cases'] if 'arm' in c)
    assert set(matrix) == {(api, phase, wait) for api in (50, 250, 1000)
                           for phase in (0, 25) for wait in (1, 2)}
    sensitivity = []
    for api in (50, 250, 1000):
        for phase in (0, 25):
            a, b = (matrix[(api, phase, wait)] for wait in (2, 1))
            sensitivity.append(dict(api_cost_ns=api, initial_phase_ns=phase,
                **{k: comparison(a[k]['modeled_ns'], b[k]['modeled_ns'])
                   for k in ('upload', 'arm', 'cold_to_armed')},
                wait_only_zero_wait_ceiling_percent=100*(
                    a['cold_to_armed']['explicit_wait_ns']-a['startup']['explicit_wait_ns']
                )/a['cold_to_armed']['modeled_ns']))
    improvements = [r['cold_to_armed']['reduction_percent'] for r in sensitivity]
    # Absolute requested-wait savings are invariant within this sampled model.
    absolute = {}
    for stage in ('upload', 'arm', 'cold_to_armed'):
        values = {r[stage]['saved_us'] for r in sensitivity}
        assert len(values) == 1
        absolute[stage] = values.pop()
    upload = next(c for c in reports['micropython-baseline']['cases'] if 'arm' in c)['upload']
    ownership_reads = sum(upload['rpc_breakdown'][op]
                          for op in ('frequency', 'read:rst_n', 'read:uio_oe_pico'))
    return dict(passed=True, source_commit=before['source_commit'],
        frozen_baseline=before['frozen_baseline'], production_inputs_unchanged=True,
        pre_run_receipt_sha256=sha(base/'before.json'),
        predeclared_plan_sha256=before['inputs_sha256']['docs/controller-latency-plan.md'],
        plan_binding='Top-level receipt made before execution; original per-run manifests are unmodified.',
        runtime_image=before['runtime_image'], auditor_sha256=negative['auditor_sha256'],
        captured_fixture_sha256=captures[0], runs=runs, execution_cases=30,
        cpython_micropython_modeled_results_match=True,
        nominal_api_cost_ns=250, nominal=nominal, sensitivity=sensitivity,
        interpretation=dict(
            absolute_requested_wait_savings_us=absolute,
            savings_invariant_across_sampled_api_costs=True,
            qualification='First-poll ACKs and modeled exact requested waits; not measured board savings.',
            post_startup_span='A segment of the recorded cold trial, not a demonstrated reusable warm-trial lifecycle.',
            ownership_reads_in_64_word_upload=ownership_reads,
            api_calls_in_64_word_upload=upload['rpc_count'],
            ownership_read_fraction=ownership_reads/upload['rpc_count'],
            ack_retry='Additional ACK polls add waits and reads, not new request frames; retries were not profiled.'),
        negative_controls=negative,
        retained_failed_audits=[str(p.relative_to(base)) for p in sorted(base.glob('*/audit-failed*.json'))],
        decision=dict(required_cold_improvement_percent=10,
            observed_cold_improvement_percent=[min(improvements), max(improvements)],
            threshold_met=min(improvements) >= 10, deployed_wait_floor_us=2,
            predeclared_rule_retained=True,
            rule_limitation='The cold threshold is unreachable for wait-only removal with other work fixed in this grid; it does not establish that the upload gain lacks value.',
            basis='Keep the reviewed default: physical realization of requested-wait savings and an application need are unestablished. Candidate remains useful for further measurement.',
            recommendation='Keep deployed controller unchanged; retain the 1 us candidate as an experiment.'),
        limits=['Assumed uniform API costs; controller computation and USB transport are not modeled.',
                'Unix MicroPython, not the RP2 board firmware or SDK implementation.',
                'Functional RTL without SDF; no board or silicon latency measurements.',
                'Two initial phases do not establish electrical timing margin.',
                'Candidate failure-path and real-board qualification are outside this profiling study.'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = summarize(args.folder)
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result['decision'], indent=2))


if __name__ == '__main__':
    main()
