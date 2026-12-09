# SPDX-License-Identifier: Apache-2.0
"""Reject altered flex-v3 Linux records without modifying retained evidence."""
import argparse
import copy
import json
from pathlib import Path
from experiments.linux_integration.audit import audit_observations


def check(matrix):
    case=matrix/'old-late'
    original=json.loads((case/'wire/observations.json').read_text())
    console=(case/'console.log').read_text()
    assert original['hardware_profile']=='flex-v3'
    audit_observations(original,'old','late',console)
    controls=[]
    def wrong_map(data):data['pin_mapping']=[0,1,2,3]
    def wrong_mask(data):data['writable_mask']=15
    def old_profile(data):data['hardware_profile']='flex-v2'
    def wrong_physical_event(data):
        row=next(r for r in data['pin_rows'] if r['gpa0'])
        row['uio_in']^=1<<data['pin_mapping'][2]
    def unowned_old_bank_output(data):
        row=next(r for r in data['pin_rows'] if r['armed'])
        row['uio_oe']|=1<<(data['engine']*4+1)
    def route_readback(data):
        # Flip only route readback bits, preserving REQ, ACK and status.
        matches=[r for r in data['pin_rows'] if r['rst_n'] and r['ui_in']>>4==2 and r['ui_in']>>1&3==3]
        assert matches
        for row in matches:row['uo_out']^=2
    for mutate in (wrong_map,wrong_mask,old_profile,wrong_physical_event,route_readback,unowned_old_bank_output):
        data=copy.deepcopy(original);mutate(data)
        try:audit_observations(data,'old','late',console)
        except ValueError as error:controls.append(dict(control=mutate.__name__,rejected=True,reason=str(error)))
        else:raise AssertionError('altered routing evidence accepted: '+mutate.__name__)
    return dict(status='passed',copied_evidence_only=True,controls=controls)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('matrix',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    result=check(a.matrix)
    with a.output.open('x') as stream:json.dump(result,stream,indent=2);stream.write('\n')
    print(json.dumps(result))
