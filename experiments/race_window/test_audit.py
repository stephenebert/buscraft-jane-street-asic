# SPDX-License-Identifier: Apache-2.0
"""Adversarial evidence controls; no DUT execution or source mutation.

Run only against the completed new matrix. Copies or overlays evidence, then
requires rejection. A separate positive control changes a prediction and
requires its disagreement to remain a valid observed result.
"""
import argparse
import copy
import json
from pathlib import Path
import tempfile

from experiments.race_window.audit import audit, audit_observations, read, require, validate_inventory, interface


def run(directory):
    directory = Path(directory).resolve()
    baseline = audit(directory)
    require(baseline['status'] == 'qualified', 'negative controls need an independently qualified full matrix')
    plan = read(directory/'plan.json')
    spec = next(c for c in plan['cases'] if c['id'] == 'delay_0120us')
    case = directory/('old-'+spec['id'])
    original = read(case/'wire/observations.json'); console = (case/'console.log').read_text()
    mapping=interface(original)['mapping']; event_mask=1 << mapping[2]; irq_mask=1 << mapping[3]
    results = []

    def reject(name, check):
        try: check()
        except (ValueError, KeyError, IndexError) as error:
            results.append(dict(name=name, rejected=True, reason=str(error)))
        else: raise AssertionError('altered evidence accepted: '+name)

    changed = copy.deepcopy(original)
    transition = next(i for i, (a,b) in enumerate(zip(changed['pin_rows'],changed['pin_rows'][1:]),1) if a['gpa0']==0 and b['gpa0']==1)
    # Alter every duplicated P2/IRQ representation coherently, moving the edge
    # before initial INTF snapshot. The wire response must then contradict it.
    anchor = next(r['anchor_time_ps'] for r in baseline['cases'] if r['variant']=='old' and r['case_id']==spec['id'])
    for r in changed['pin_rows']:
        if anchor-1000000 <= r['t_ps'] < changed['pin_rows'][transition]['t_ps']:
            r['gpa0']=r['event']=1; r['uio_in']|=event_mask; r['uio_out']|=event_mask; r['output_value']|=4
            r['irq_n']=0; r['uio_in']&=~irq_mask; r['peer_irq_low']=1
    reject('move coherent P2 edge before requested common anchor', lambda: audit_observations(changed,'old',spec,console))

    changed = copy.deepcopy(original)
    r=next(r for r in changed['pin_rows'] if r['armed'] and r['gpa0'] and not r['irq_n'])
    r['irq_n']=1; r['uio_in']|=irq_mask; r['peer_irq_low']=0
    reject('coherently clear wire IRQ without read-clear', lambda: audit_observations(changed,'old',spec,console))

    if original.get('hardware_profile')=='flex-v3':
        changed=copy.deepcopy(original)
        row=next(r for r in changed['pin_rows'] if r['armed'])
        row['uio_oe']|=1<<(changed['engine']*4+1)
        reject('undeclared output within former fixed bank',lambda: audit_observations(changed,'old',spec,console))

    changed = copy.deepcopy(original); changed['program_words'][0] ^= 1
    reject('claim firmware different from actual public loader', lambda: audit_observations(changed,'old',spec,console))

    changed = copy.deepcopy(original); changed['guest_summary']['notifications'] += 1
    reject('spoof extra notification in result summary', lambda: audit_observations(changed,'old',spec,console))

    changed = copy.deepcopy(original)
    query = next(x for x in changed['rpc'] if x['direction']=='reply' and
                 any(y['direction']=='request' and y['payload']['id']==x['payload']['id'] and y['payload']['op']=='irq' for y in changed['rpc']))
    query['t_ps'] += 50000
    reject('change one query clock duration', lambda: audit_observations(changed,'old',spec,console))

    changed_console = console.replace('RW_CLOCK_BEGIN ', 'REMOVED_CLOCK_BEGIN ', 1)
    reject('remove evidence of first IRQ completion before clocks', lambda: audit_observations(original,'old',spec,changed_console))

    suite=read(directory/'execution-summary.json'); suite['cases'].pop()
    reject('omit an unfavorable matrix case', lambda: validate_inventory(plan,suite))

    def overlay(change_plan=False, change_source=False):
        with tempfile.TemporaryDirectory(prefix='race-window-evidence-control-') as name:
            root=Path(name)
            for p in directory.iterdir():
                if (change_plan and p.name=='plan.json') or (change_source and p.name=='sources'): continue
                (root/p.name).symlink_to(p, target_is_directory=p.is_dir())
            if change_plan:
                value=copy.deepcopy(plan); value['cases'][0]['expected']['old']['notifications']+=1
                (root/'plan.json').write_text(json.dumps(value,indent=2)+'\n')
            if change_source:
                # Only changed source is copied. Remaining source paths point
                # to original read-only inputs; no saved run file is touched.
                manifest=read(directory/'source-manifest.json')
                target='experiments/race_window/guest.c'
                for relative in manifest:
                    dest=root/'sources'/relative; dest.parent.mkdir(parents=True,exist_ok=True)
                    if relative==target: dest.write_text((directory/'sources'/relative).read_text()+'\n/* altered */\n')
                    else: dest.symlink_to(directory/'sources'/relative)
            return audit(root)
    reject('revise predictions after frozen plan', lambda: overlay(change_plan=True))
    reject('replace guest source after frozen manifest', lambda: overlay(change_source=True))

    if original.get('hardware_profile') in ('flex-v2','flex-v3'):
        changed=copy.deepcopy(original);changed['engine'] ^= 1
        reject('mislabeled candidate engine',lambda: audit_observations(changed,'old',spec,console))
        changed=copy.deepcopy(original);changed['hardware_profile']='legacy-v1';changed['engine']=0
        reject('candidate transport mislabeled legacy',lambda: audit_observations(changed,'old',spec,console))

    # Outcome disagreements must be reported, not rejected as bad execution.
    contrary=copy.deepcopy(spec); contrary['expected']['old']['notifications']+=1
    result=audit_observations(original,'old',contrary,console)
    require(result['qualification']=='passed' and any(d['field']=='notifications' for d in result['discrepancies']),
            'valid disagreement was discarded or coerced to prediction')
    return dict(schema='mcp23017-race-window-negative-controls-v1',status='passed',
                negative_controls=results, rejected_count=len(results),
                positive_controls=[dict(name='retain a valid prediction disagreement',passed=True)],
                scope='Detects specified incoherent or drifted evidence; not malicious-host-proof attestation.')


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('directory',type=Path); p.add_argument('--output',type=Path,required=True)
    args=p.parse_args(); require(not args.output.exists(),'refusing existing control report')
    result=run(args.directory); args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'status':result['status'],'rejected':result['rejected_count'],'positive_controls':len(result['positive_controls'])}))
