"""Copied-evidence controls; never alter the retained simulation observations."""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.linux_integration.audit import audit_observations, frames, interface


def main():
    parser=argparse.ArgumentParser();parser.add_argument('matrix',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();assert not args.output.exists()
    case=args.matrix/'old-late'
    original=json.loads((case/'wire/observations.json').read_text())
    console=(case/'console.log').read_text()
    mapping=interface(original)['mapping']; event_mask=1 << mapping[2]; irq_mask=1 << mapping[3]
    audit_observations(original,'old','late',console)
    results=[]

    def reject(name,edit):
        data=copy.deepcopy(original);text=console
        text=edit(data,text)
        try:audit_observations(data,'old','late',text)
        except ValueError as error:results.append({'control':name,'rejected':True,'reason':str(error)})
        else:raise AssertionError('invalid evidence accepted: '+name)

    def moved_event(data,text):
        decoded=frames(data['pin_rows'])
        target=next(f for f in decoded if f['bytes']==[65,0,0] and f['begin']>data['arm_completed_ps'])
        earlier=target['pulses'][9+9+1]['fall']
        original_edge=next(b['t_ps'] for a,b in zip(data['pin_rows'],data['pin_rows'][1:]) if not a['gpa0'] and b['gpa0'])
        for row in data['pin_rows']:
            if earlier<=row['t_ps']<original_edge:
                row.update(gpa0=1,event=1,irq_n=0,peer_irq_low=1)
                row['uio_in']=(row['uio_in']|event_mask)&~irq_mask
                row['uio_out']|=event_mask;row['output_value']|=4
        return text
    reject('coherent_event_one_data_edge_early',moved_event)

    def alias(data,text):
        next(row for row in data['pin_rows'] if row['gpa0']==1)['uio_in']^=event_mask
        return text
    reject('input_alias_mismatch',alias)

    def loader(data,text):
        data['program_words'][0]^=1
        return text
    reject('wrong_reported_firmware',loader)

    def notifications(data,text):
        old=copy.deepcopy(data['guest_summary'])
        data['guest_summary']['notifications']=1
        data['guest_summary']['event_ids']=2
        for row in data['rpc']:
            if row['direction']=='request' and row['payload']['op']=='finish':
                row['payload']['summary']=copy.deepcopy(data['guest_summary'])
        lines=[]
        for line in text.splitlines():
            if line.startswith('LI_SUMMARY '):line='LI_SUMMARY '+json.dumps(data['guest_summary'])
            if line.startswith('LI_REQUEST ') and json.loads(line[len('LI_REQUEST '):])['op']=='finish':
                entry=json.loads(line[len('LI_REQUEST '):]);entry['summary']=copy.deepcopy(data['guest_summary'])
                line='LI_REQUEST '+json.dumps(entry)
            lines.append(line)
        return '\n'.join(lines)
    reject('coherent_false_user_notification',notifications)

    def irq(data,text):
        for row in data['pin_rows']:
            if row['gpa0'] and row['irq_n']==0:
                row['irq_n']=1;row['peer_irq_low']=0;row['uio_in']|=irq_mask
        return text
    reject('coherent_missing_pending_irq',irq)

    def wrong_case(data,text):
        data['condition']='before'
        return text
    reject('case_identity_mismatch',wrong_case)
    if original.get('hardware_profile') in ('flex-v2','flex-v3'):
        def wrong_engine(data,text):
            data['engine'] ^= 1
            return text
        reject('wrong_candidate_engine',wrong_engine)
        def wrong_profile(data,text):
            data['hardware_profile']='legacy-v1';data['engine']=0
            return text
        reject('candidate_mislabeled_as_legacy',wrong_profile)
    report={'schema':'full-linux-evidence-controls-v1','status':'passed',
            'copied_evidence_only':True,'controls':results}
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':'passed','rejected_controls':len(results)}))


if __name__=='__main__':main()
