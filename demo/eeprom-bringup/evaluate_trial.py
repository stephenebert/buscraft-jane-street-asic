#!/usr/bin/env python3
"""Check saved trial wires/logs against a separately acquired host probe record.

This checks finite evidence and stated timing assumptions. It does not certify
analog behavior, flashed binary identity, oscillator drift or hardware origin.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import statistics
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from measurement_decode import audit_file, read_capture
from collect import json_object

def need(ok, message):
    if not ok: raise ValueError(message)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def edges(data,bit,level=None):
    return [i for i in range(1,len(data)) if ((data[i]^data[i-1])>>bit)&1 and (level is None or ((data[i]>>bit)&1)==level)]
def signal(data,bit,i):return (data[i]>>bit)&1

def collection(folder,role):
    record=json_object((folder/'report.json').read_bytes())
    need(record.get('status')=='collected' and record.get('acquisition_ok') is True,'Acquisition is not complete')
    for name,item in record['streams'].items():
        need(item['path']==name+'.raw','Unexpected raw path')
        path=folder/item['path']
        need(sha(path)==item['sha256'] and path.stat().st_size==item['bytes'],'Changed raw stream: '+name)
    raw=folder/(role+'.raw')
    decoded=audit_file(raw)
    need(decoded['status']=='accepted','Measurement frame rejected: '+str(decoded.get('error')))
    header,payload=read_capture(raw)
    return record,decoded,header,payload

def text_record(folder,role,item):
    lines=(folder/(role+'.raw')).read_text().splitlines()
    results=[json_object(line) for line in lines if line.startswith('{')]
    need(len(results)==1 and results[0]==item['result'],'Raw/result mismatch: '+role)
    if role=='host':
        events=[]
        for line in lines:
            if line.startswith('event '):
                m=re.fullmatch(r'event kind=(\d+) cycle=(\d+) value=(\d+)',line)
                need(m is not None,'Invalid raw host event')
                events.append(dict(zip(('kind','cycle','value'),map(int,m.groups()))))
        need(events==item['events'],'Raw/event mismatch')
        ends=[line for line in lines if line.startswith('END ')]
        need(ends==['END eeprom-host-v1 events='+str(len(events))] and lines[-1]==ends[0],'Missing/invalid host end marker')
        need(item['host_event_end_count']==len(events),'Host event count mismatch')
        return results[0],events
    return results[0]

def probe_ratio(data,bit,nominal,minimum_periods):
    rises=edges(data,bit,1);periods=[b-a for a,b in zip(rises,rises[1:])]
    need(len(periods)>=minimum_periods,'Too few complete probe periods')
    need(min(periods)>=nominal-1 and max(periods)<=nominal+1,'Probe has missing/irregular pulses')
    mean=statistics.mean(periods)
    need(abs(mean/nominal-1)<=0.001,'Probe/sample clock ratio outside declared 0.1% window')
    return dict(periods=len(periods),mean=mean,minimum=min(periods),maximum=max(periods))

def evaluate(trial_dir,probe_dir):
    report={'schema':'eeprom-bringup-trace-evaluation-v1','status':'rejected',
      'physical_success_claimed':False,'origin':'unclassified',
      'scope':'Finite digital trace/log acceptance under the predeclared clock/phase allowance; no analog, firmware-identity or universal timing certification.',
      'evaluator_sha256':sha(Path(__file__)),'checks':[]}
    def check(ok,name):need(ok,name);report['checks'].append(name)
    try:
        trial,decoded,h,data=collection(trial_dir,'recorder')
        probe,pdecoded,ph,packed=collection(probe_dir,'probe')
        check(trial['mode']=='trial' and probe['mode']=='probe','Distinct trial/probe acquisition modes')
        check(h['profile']=='recorder8' and ph['profile']=='host-probe','Correct measurement profiles')
        check(trial['ports']['host']==probe['ports']['probe'],'Host probe and trial name the same explicit USB port')
        report['origin']=trial.get('provenance',{}).get('origin','unclassified')
        report['case_id']=case_id=trial['case_id']
        cases=json.loads((HERE/'cases.json').read_text())['cases'];need(case_id in cases,'Unknown case')
        case=cases[case_id];check(trial['case']==case,'Case agrees with committed fixture matrix')
        host,events=text_record(trial_dir,'host',trial['streams']['host'])
        controller=text_record(trial_dir,'controller',trial['streams']['controller'])
        check(host['error']==case['expected_host_error'] and host['model_error']==case['expected_model_error'],'Expected host/model outcome')
        check(host['capture_loss']==0 and not host['event_overflow'],'No host sample/event loss')
        check(controller['trigger_seen']==1 and controller['case_budget_ok']==1 and controller['done_elapsed_us']<=10000,'Controller trigger and finite cleanup budget')
        check(controller['program_called']==1 and controller['program_ret']==2,'Controller reports complete programming write')
        probe_data=bytes((packed[i//8]>>(i%8))&1 for i in range(len(packed)*8))
        host_clock=probe_ratio(probe_data,0,20,1000)
        recorder_clock=probe_ratio(data,3,10,200)
        report['clock_ratios']={'host':host_clock,'recorder':recorder_clock}
        hr,rr=host_clock['mean'],recorder_clock['mean']
        host_outputs=((1<<11)-1)|(1<<20)|(1<<21)
        check(not (ph['cleanup_gpio_oe']&(1<<28)) and (ph['cleanup_gpio_oe']&host_outputs)==host_outputs and not(ph['cleanup_gpio_levels']&host_outputs),'Host calibration leaves probe input and every promised host output low')
        check(not (h['cleanup_gpio_oe']&255),'Recorder channels remain inputs')
        check(signal(data,0,0)==1 and signal(data,1,0)==1 and signal(data,2,0)==1 and signal(data,7,0)==1 and signal(data,4,0)==0,'Initial idle bus, active trigger/reset and low DONE')
        resets=edges(data,7,0);done=edges(data,4,1);triggers=edges(data,2,0)
        check(len(resets)==len(done)==len(triggers)==1,'Exactly one reset, DONE and trigger fall')
        reset,done_at= resets[0],done[0]
        check(len(edges(data,7))==1 and len(edges(data,4))==1 and len(edges(data,2))==1,'No spurious control edges')
        check(abs(triggers[0]-reset)<=2,'Trigger falls with reset cleanup')
        check(data[-1]&3==3 and not signal(data,7,len(data)-1),'Final bus released with reset asserted')
        check(done_at/rr<=10000,'Independently observed DONE inside 10 ms relative budget')
        if case_id not in ('stale_choice','stopped_host'):
            check(done_at<=reset+2 and reset/rr<=10000,'Normal DONE precedes timely reset')
        # Every public request toggle while reset is released must acquire ACK.
        req=[i for i in edges(data,5) if i<reset];acks=[i for i in edges(data,6) if i<reset]
        check(signal(data,5,0)==signal(data,6,0),'Initial host request/ACK agree')
        pending=[];used=set()
        for j,q in enumerate(req):
            matches=[a for a in acks if a>=q and a<(req[j+1] if j+1<len(req) else reset) and signal(data,6,a)==signal(data,5,q)]
            check(len(matches)==1,'Request has exactly one matching ACK')
            a=matches[0];used.add(a);pending.append((a-q)/rr)
        orphan=set(acks)-used
        check(bool(req) and all(a>=reset-2 and signal(data,6,a)==0 for a in orphan) and len(orphan)<=1,'No missing/orphan ACK except reset-associated mask-low within two samples')
        check(max(pending)<=101,'Public ACK service within 100 us plus sampling allowance')
        report['maximum_ack_service_probe_periods']=max(pending)
        def mapped(cycle):return cycle*rr/hr
        def uncertainty(sample):return (5+0.001*(sample/rr))*rr
        divergent=[e for e in events if e['kind']==4 and e['value']&1]
        fixed=case['mask']!=3
        check(len(divergent)==(0 if fixed else 1) and host['decisions']==(0 if fixed else 1),'Expected comparison/selection count')
        launches=[e for e in events if e['kind']==6]
        grants=[e for e in events if e['kind']==5]
        check(len(grants)==len(launches),'Each authorized grant has exactly one recorded launch')
        pending_proposal=None;pending_grant=None;awaiting_master=False
        for e in events:
            kind=e['kind']
            if kind==4:
                check(pending_proposal is None and not awaiting_master,'Proposal follows completed prior response')
                check(e['value'] in (256,257,512,513),'Known proposal response kind')
                pending_proposal=e
            elif kind==5:
                check(pending_proposal is not None and pending_grant is None,'Grant follows exactly one proposal')
                check(e['cycle']>=pending_proposal['cycle'],'Grant does not predate its proposal')
                pending_grant=e
            elif kind==6:
                check(pending_proposal is not None and pending_grant is not None,'Launch follows its authorization')
                check(e['value']==pending_grant['value'] and e['cycle']>=pending_grant['cycle'],'Launch value/time agree with its grant')
                if pending_proposal['value']>>8==1:check(e['value'] in (0,1),'ACK grant is a bit')
                else:awaiting_master=True
                pending_proposal=pending_grant=None
            elif kind==7:
                check(awaiting_master and e['value']==1,'Exactly one controller NACK follows a read reply')
                awaiting_master=False
            elif kind==8:
                check(e is events[-1] and case_id in ('stale_choice','stopped_host'),'Only expected terminal abort')
                check(e['value']==(9 if case_id=='stale_choice' else 2),'Expected abort reason in event stream')
                pending_proposal=pending_grant=None
            else:
                check(pending_proposal is None and not awaiting_master,'Observed boundary/byte follows completed response')
        check(pending_proposal is None and pending_grant is None and not awaiting_master,'No incomplete event protocol')
        wire=decoded['decoded']['i2c'];segments=wire['segments'];wire_events=wire['events']
        check(bool(segments),'Observed programming transaction')
        pairs=lambda seg:[(x['value'],x['ack_bit']) for x in seg['bytes']]
        check(pairs(segments[0])==[(160,0),(3,0),(202,0)] and segments[0]['termination']=='STOP','Actual programming bytes, ACKs and STOP')
        program_stop=segments[0]['end_sample']
        report['program_stop_sample']=program_stop
        expected=[[(160,0),(3,0),(202,0)]]
        if case_id in ('paired_busy','fixed_busy','busy_no_retry'):expected.append([(160,1)])
        if case['expected_read_byte'] is not None:expected.extend([[(160,0),(3,0)],[(161,0),(202,1)]])
        fault=case_id in ('stale_choice','stopped_host')
        check(host['selected']==(case['policy'] if not fixed and not fault else 0),'Host selected model agrees with case')
        if not fault:
            check(wire['valid'],'Complete unambiguous I2C decoding')
            check([pairs(s) for s in segments]==expected,'Exact independent bytes and ACKs for this case')
            check(segments[-1]['termination']=='STOP','Final observed STOP')
            check(host['transfers']==sum(seg['termination']=='STOP' for seg in segments) and host['nacks']==(1 if case_id in ('paired_busy','fixed_busy','busy_no_retry') else 0),'Host transfer and NACK counts agree with wires')
            check(host['read_valid']==(case['expected_read_byte'] is not None),'Host read validity matches case')
            if host['read_valid']:check(host['read_byte']==202,'Host received expected byte')
            if case['expected_read_byte'] is not None:
                a=controller['read_attempts'][controller['attempts']-1]
                check(a['pointer_ret']==1 and a['read_called']==1 and a['read_ret']==1 and a['byte']==202 and a['read_stop_seen']==1,'Controller actual successful read agrees')
            else:
                a=controller['read_attempts'][0]
                check(a['pointer_ret']==-1 and not a['read_called'],'No-retry failure preserves NACK without fabricated read')
            master_events=[e['value'] for e in events if e['kind']==7]
            master_wire=[b['ack_bit'] for seg in segments if seg['direction']=='read' for b in seg['bytes'] if b['role']!='address']
            check(master_events==master_wire,'Master ACK event count/values agree with independent wire')
            # Match each launched target ACK/data to the independent wire result.
            replies=[];received=[]
            for seg in segments:
                for byte in seg['bytes']:
                    if byte['role']=='address' or seg['direction']=='write':
                        replies.append((byte['ack_bit'],byte['ack_sample']));received.append(byte['value'])
                    else:replies.append((byte['value'],byte['data_samples'][0]))
            check([e['value'] for e in events if e['kind']==3]==received,'Host RX observations equal actual target-received bytes')
            check(len(launches)==len(replies),'Every wire reply has exactly one host launch')
            service=[]
            for launch,(value,sample) in zip(launches,replies):
                delta=sample-mapped(launch['cycle']);u=uncertainty(sample)
                check(value==launch['value'],'Launched value agrees with wire')
                check(-u<=delta and delta+u<=200*rr,'Observed reply launch fits guarded freshness window')
                service.append((delta+u)/rr)
            report['maximum_guarded_launch_service_probe_periods']=max(service)
            for kind,names in ((1,('START','REPEATED_START')),(2,('STOP',))):
                hs=[e['cycle'] for e in events if e['kind']==kind]
                ws=[e['sample'] for e in wire_events if e['kind'] in names]
                check(len(hs)==len(ws) and all(abs(mapped(c)-w)<=uncertainty(w) for c,w in zip(hs,ws)),'Host boundary timestamps agree with independently sampled '+names[0])
            if case_id in ('paired_busy','fixed_busy'):
                gap=(segments[2]['start_sample']-segments[1]['end_sample'])/rr
                check(gap>=4999,'Retry follows independently observed NACK STOP by at least 5 ms within sampling allowance')
                check(controller['attempts']==2 and controller['retry_wait_us']>=5000,'Controller records the declared single retry')
                report['retry_gap_probe_periods']=gap
            else:check(controller['attempts']==1,'Exactly one controller read attempt')
            # Even instant/fixed cases are deliberately scheduled in the disagreement window.
            disputed=segments[1]['bytes'][0]['ack_sample']
            check(0<(disputed-program_stop)/rr<2000-5,'First read address sampled while timed programming is still busy')
            if divergent:
                proposal=mapped(divergent[0]['cycle']);release=disputed
                candidate=[e for e in launches if e['cycle']>=divergent[0]['cycle']][0]
                upto=int(mapped(candidate['cycle'])-uncertainty(release))
                begin=max(0,int(proposal+uncertainty(release)))
                check(upto-begin>=180*rr and all((b&3)==1 for b in data[begin:upto]),'Disagreement holds SCL low and SDA released before choice')
        else:
            check(len(segments)>=2 and segments[1]['bytes'] and segments[1]['bytes'][0]['value']==160,'Fault wire really contains the pending address A0')
            check(all(e['code']=='unterminated_transaction' for e in wire['errors']),'Fault trace has no unexplained bus ambiguity')
            check(host['transfers']==1 and host['nacks']==0,'Fault host stopped after programming transfer')
            check([e['value'] for e in events if e['kind']==3]==[160,3,202,160],'Fault host observed correct programming and pending address')
            check(not any(a['read_called'] or a['read_ret']==1 or a['read_stop_seen'] for a in controller['read_attempts']),'Fault controller does not fabricate a successful read')
            check(1<=controller['attempts']<=2 and controller['read_attempts'][0]['pointer_called']==1,'Fault controller actually attempted pending address')
            p=divergent[0];check(not any(e['cycle']>=p['cycle'] for e in launches),'No reply launch after invalidated/stopped choice')
            check(len(launches)==3 and not host['read_valid'],'Only initial programming replies launched')
            check(events[-1]['kind']==8,'Fault records terminal abort')
            begin=int(mapped(p['cycle'])+uncertainty(mapped(p['cycle'])))
            releases=[s for s in edges(data,1,1) if s>=begin]
            check(bool(releases),'Held clock eventually released');release=releases[0]
            check(all((b&3)==1 for b in data[begin:release]),'Pending reply stays SCL low/SDA released')
            if case_id=='stale_choice':
                check(abs(release-reset)<=3 and (reset-begin)/rr>=2400,'Stale decision abort releases clock through reset')
            else:
                check(done_at<release<reset and 12800<=release/rr<=13150,'Watchdog-consistent release precedes late host reset after controller DONE')
            report['fault_clock_release_sample']=release
        report.update(status='passed_trace_checks',inputs={str(trial_dir/'report.json'):sha(trial_dir/'report.json'),str(probe_dir/'report.json'):sha(probe_dir/'report.json')},
          nominal_time_basis='Probe periods: nominal 1 us from divide-by-20 FPGA core; no external SI calibration',
          phase_and_drift_allowance='5 probe periods + 0.1% of elapsed recorder time',
          physical_success_claimed=False)
    except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
        report['error']=str(exc)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--trial',type=Path,required=True)
    p.add_argument('--probe',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();need(not a.output.exists(),'Output exists; choose fresh path')
    report=evaluate(a.trial.resolve(),a.probe.resolve());a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open('x') as f:json.dump(report,f,indent=2,sort_keys=True);f.write('\n')
    print(report['status'],a.output)
    return 0 if report['status']=='passed_trace_checks' else 1
if __name__=='__main__':sys.exit(main())
