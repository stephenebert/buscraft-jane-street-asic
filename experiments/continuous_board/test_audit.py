# SPDX-License-Identifier: Apache-2.0
import argparse, copy, json
from pathlib import Path
from experiments.continuous_board.audit import audit_data


def check(output):
    original=[json.loads((output/(n+'.json')).read_text()) for n in ('result','pins','rpc','bus','events')]
    audit_data(*original)
    mutations=[]
    def wrong_hash(data):data[0]['report'][0]['final']['program_sha256']='0'*64
    def false_negative(data):data[0]['report'][1]['result']['event_seen']=True
    def frozen_clock(data):data[0]['report'][1]['expired']['edges']=data[0]['report'][1]['before']['edges']
    def wrong_edge(data):data[4][0]['t_ps']+=12_000_000
    def enabled_after_cleanup(data):data[0]['report'][0]['pins']['uio_oe']=0x40
    def wrong_physical_event(data):
        engine=data[0]['engine'];event_mask=1<<(5 if engine==0 else 1);old_mask=1<<(engine*4+1)
        for row in data[4]:
            if row['uio_out']&event_mask:
                row['uio_out']=(row['uio_out']&~event_mask)|old_mask
                row['uio_oe']=(row['uio_oe']&~event_mask)|old_mask
    def changed_route_readback(data):
        row=next(row for before,row in zip(data[1],data[1][1:]) if before['rst_n'] and row['rst_n']
                 and (before['uo_out']^row['uo_out'])&1 and (row['ui_in']>>1)&3==3
                 and row['ui_in']>>4 in range(2,6))
        row['uo_out']^=2
    controls=(wrong_hash,false_negative,frozen_clock,wrong_edge,enabled_after_cleanup)
    if original[0].get('hardware_profile')=='flex-v3':controls+=(wrong_physical_event,changed_route_readback)
    for mutate in controls:
        data=copy.deepcopy(original);mutate(data)
        try:audit_data(*data)
        except AssertionError:mutations.append(dict(name=mutate.__name__,rejected=True))
        else:raise AssertionError('corruption accepted: '+mutate.__name__)
    return dict(status='passed',controls=mutations)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);a=p.parse_args()
    report=check(a.output);(a.output/'audit-controls.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
