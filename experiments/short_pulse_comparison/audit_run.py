#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Re-audit every frozen comparison case; a tie is retained, not called a win."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.short_pulse_comparison.audit import audit
from experiments.short_pulse_comparison.run import contract_for, extract, observations_from_csv, sha, save
from experiments.short_pulse_comparison.test_audit import controls

def examine(folder):
    declaration=json.loads((folder/'declaration.json').read_text())
    assert all(sha(folder/n)==value for n,value in declaration['frozen_inputs'].items()), 'frozen input changed'
    finish=json.loads((folder/'finish.json').read_text())
    assert finish==dict(returncode=0,frozen_inputs_unchanged=True,baseline_and_prior_evidence_unchanged=True), 'execution or preservation failed'
    matrix=json.loads((folder/'matrix.json').read_text())
    assert len(matrix)==12 and len({s['id'] for s in matrix})==12
    for case in {s['case'] for s in matrix}:
        raw=json.loads((folder/'input-recordings'/f'{case}.json').read_text())
        assert extract(raw)==json.loads((folder/'inputs'/f'{case}.json').read_text()), 'input extraction changed'
    for spec in matrix:
        path=folder/spec['id']
        assert observations_from_csv(path,spec)==json.loads((path/'observations.json').read_text()), 'CSV normalization differs'
        stimulus=json.loads((folder/'inputs'/(spec['case']+'.json')).read_text())
        assert contract_for(spec,stimulus)==json.loads((path/'contract.json').read_text()), 'derived contract differs'
    cases=[]
    for spec in matrix:
        if spec['isolated']:continue
        busy=folder/spec['id']
        isolated=busy.parent/'isolated'
        row=dict(id=spec['id'])
        for label,path in [('busy',busy),('isolated',isolated)]:
            try:
                row[label]=audit(path/'observations.json',isolated/'observations.json',path/'contract.json')
            except Exception as error:
                row[label]=dict(status='failed',error=str(error))
        cases.append(row)
    passed=all(r[k]['status']=='passed' for r in cases for k in ('busy','isolated'))
    return dict(schema='short-pulse-comparison-audit-v1',status='qualified_tie' if passed else 'inconclusive',
        conclusion=('Both implementations satisfy all three pulse/UART contracts. The proposed autonomous concurrency advantage is falsified for these cases.' if passed else
                    'At least one contract failed. This is not evidence of superiority; inspect and retain failures.'),
        phase=declaration['phase'],cases=cases,
        scope='Actual RTL public-pin open-loop replay of retained Linux inputs; no new Linux execution, SDF, silicon or developer-preference result.')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True)
    args=parser.parse_args()
    path=args.run/'audit.json'
    if path.exists():parser.error('refusing to replace existing audit')
    report=examine(args.run)
    save(path,report)
    control_rows=[]
    if report['status']=='qualified_tie':
        for item in report['cases']:
            busy=args.run/item['id']
            isolated=busy.parent/'isolated'
            control_rows.append(dict(id=item['id'],controls=controls(
                busy/'observations.json',isolated/'observations.json',busy/'contract.json')))
        save(args.run/'controls.json',dict(status='passed' if all(r['controls']['passed'] for r in control_rows) else 'failed',cases=control_rows))
        assert all(r['controls']['passed'] for r in control_rows), 'observer controls failed'
    print(report['status']+': '+report['conclusion'])
    return 0 if report['status']=='qualified_tie' else 1

if __name__=='__main__':
    raise SystemExit(main())
