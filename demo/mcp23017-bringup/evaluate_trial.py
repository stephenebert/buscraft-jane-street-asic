#!/usr/bin/env python3
"""Check recorded completed-workload functionality; no electrical certification.

Fault cases are preserved for separate waveform review and never receive a
completed-workload verdict from this evaluator.
"""
import argparse
import hashlib
import json
from pathlib import Path
import decode_capture as D
HERE=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def require(ok,message):
    if not ok:raise ValueError(message)
def evaluate(case,host,controller,transport,events,header,payload):
    require(case['expected_host_error']=='ok','Fault captures require their explicit abort/watchdog review; no completed-workload verdict')
    require(host['transport_ok'] is True and host['error']=='ok' and host['model_error']=='ok' and
            host['capture_loss']==0 and host['event_overflow'] is False,'Host did not complete cleanly')
    require(controller['workload_complete'] is True and controller['workload_error']=='none','Controller did not complete')
    require(transport['trigger_seen'] is True and transport['case_budget_ok'] is True and
            transport['released_levels_sda_bit0_scl_bit1']==3,'Controller trigger/budget/release failed')
    require(controller['lock_held']==[0,0,0] and controller['lock_acquisitions']==controller['lock_releases'], 'Unbalanced source lock shims')
    # These counts and cached register values belong to the frozen, bounded
    # Linux port, not arbitrary Linux drivers or a general MCP23017 emulator.
    locks=[1,3,14 if case['fixed'] else 15] if case['dump'] else [1,0,5]
    require(controller['lock_acquisitions']==locks,'Source lock activity differs from the frozen workload')
    require(controller['delivered']==case['expected_delivered'] and
            host['pending']==case['expected_pending'] and controller['final_irq']==int(case['expected_pending']),
            'Wrong notification/pending outcome')
    require((controller['fixed'],controller['dump'],controller['event_expected'])==(case['fixed'],case['dump'],case['event']), 'Controller configuration mismatch')
    decoded=D.decode_samples(header,payload)
    require(decoded['probe']['firmware_ratio_matches'],'Recorder probe ratio contradicts recorded samples')
    functional=D.check_effects(decoded,payload,event=bool(case['event']),policy=int(case['policy']==1))
    reads=controller['reads'];wire=functional['reads']
    require(wire==[dict(register=r['register'],bytes=r['bytes']) for r in reads], 'Wire and controller returned bytes differ')
    sequence=([14] if case['fixed'] else [14,16]) if case['dump'] else []
    phase=[1]*len(sequence);sequence += [14,16,18];phase += [2,2,2]
    require([r['register'] for r in reads]==sequence and [r['phase'] for r in reads]==phase, 'Wrong diagnostic/handler read sequence')
    pending=bool(case['event'])
    require(controller['initial_irq']==int(pending),'Controller initial IRQ contradicts event and waveform')
    after_dump=pending
    for r in reads:
        require(r['irq_before']==int(pending),'Controller pre-read IRQ contradicts pending state')
        if r['register'] in (16,18) and case['policy']==1:pending=False
        require(r['irq_after']==int(pending),'Controller post-read IRQ contradicts observed effect')
        if r['phase']==1:after_dump=pending
    require(controller['after_dump_irq']==int(after_dump),'Controller post-dump IRQ contradicts observed effects')
    dump=''
    if case['dump']:
        values=[(0,65535),(2,0),(4,1),(6,0),(8,0),(10,0),(12,0),(14,int(case['event']))]
        if not case['fixed']:values.append((16,int(case['event'])))
        values.append((20,0))
        dump=''.join('%02x: %04x\n' % pair for pair in values)
    require(controller['dump_hex']==dump.encode('ascii').hex(),'Diagnostic dump contradicts the frozen source workload')
    require(len(transport['io'])==len(reads),'Missing controller transport record')
    for io,r in zip(transport['io'],reads):
        require(r['complete'] is True and r['transport_result']==0 and io['pointer_called'] is True and
                io['pointer_ret']==1 and io['read_called'] is True and io['read_ret']==2 and io['stop_seen'] is True and
                io['register']==r['register'] and io['bytes']==r['bytes'],'Incomplete or inconsistent board I2C transport')
    require(host['transfers']==len(reads) and host['commits']==2*len(reads) and host['elapsed_us']<10000,
            'Host transfer count, effect count or deadline mismatch')
    commits=[e for e in events if e['kind']==9]
    require(len(commits)==2*len(reads),'Missing host commit events')
    expected=[]
    pending=bool(case['event'])
    for r in wire:
        for n,value in enumerate(r['bytes']):
            clear=n==0 and r['register'] in (16,18) and pending and case['policy']==1
            expected.append(value | (int(clear)<<8) | (r['register']<<16) | (n<<24))
            if clear:pending=False
    require([e['value'] for e in commits]==expected,'Host commit effects do not match decoded wire')
    for kind in (5,6):
        require([e['value'] for e in events if e['kind']==kind]==expected,'Grant/launch effects do not match committed bytes')
    require(not any(e['kind']==8 for e in events) and len([e for e in events if e['kind']==11])==1,'Unexpected abort or missing DONE log')
    require(all(a['cycle']<b['cycle'] for a,b in zip(commits,commits[1:])),'Commit timestamps not ordered')
    stage,index,last_cycle=0,0,0
    for e in events:
        if e['kind'] not in (4,5,6,9):continue
        require(index<len(expected),'Extra effect decision')
        require(e['kind']==(4,5,6,9)[stage],'Proposal/grant/launch/commit order violated')
        if stage==0:
            require((e['value'] & ~768)==(expected[index] & ~256),'Proposal identifies a different byte')
            require(e['cycle']>=last_cycle,'Proposal predates preceding committed effect')
        else:
            require(e['value']==expected[index] and e['cycle']>=last_cycle,'Effect or causal timestamp changed')
        if stage==3:require(e['cycle']>last_cycle,'Commit preceded emission')
        last_cycle=e['cycle'];stage+=1
        if stage==4:stage=0;index+=1
    require(stage==0 and index==len(expected),'Incomplete effect decision')
    done=next(e for e in events if e['kind']==11)
    require(done['cycle']>=last_cycle and
            events.index(done)>max(i for i,e in enumerate(events) if e['kind']==9),
            'DONE precedes committed effects')
    return dict(status='passed_recorded_functional_checks',functional=functional,
                physical_acceptance_verified=False,timing_qualification_complete=False,
                limits=['No analog rise-time, voltage or absolute clock qualification.',
                        'No RP2040 worst-case service/PIO-DMA execution bound.',
                        'A source-grounded bounded port, not full Linux.',
                        'Recorder replaces loader request/ACK channels with IRQ/policy.'])
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--input',type=Path,required=True);ap.add_argument('--output',type=Path,required=True)
    a=ap.parse_args();require(not a.output.exists(),'Output exists; choose a fresh file')
    root=a.input.resolve();report=dict(schema='mcp23017-recorded-functional-review-v1',status='rejected',physical_acceptance_verified=False,
        sources={p.name:sha(p) for p in [Path(__file__),HERE/'decode_capture.py',HERE/'cases.json']})
    try:
        acquisition=json.loads((root/'report.json').read_text());report['acquisition_sha256']=sha(root/'report.json')
        require(acquisition['schema']=='mcp23017-bringup-acquisition-v1' and acquisition['acquisition_ok'] is True,'Acquisition did not complete')
        name=acquisition['case_id'];case=json.loads((HERE/'cases.json').read_text())['cases'][name]
        require(acquisition['case']==case,'Case differs from frozen specification')
        streams=acquisition['streams']
        for role in ('host','controller','recorder'):
            s=streams[role];require(s['path']==role+'.raw' and sha(root/s['path'])==s['sha256'],'Saved raw role data changed')
        # Reparse the actual transcripts through the collector state machine.
        # The saved summary alone cannot authenticate its own JSON fields.
        import tempfile
        import collect as C
        parsed={}
        with tempfile.TemporaryDirectory(prefix='mcp-evaluation-') as temp:
            for role in ('host','controller','recorder'):
                channel=C.Channel(role,Path(temp)/(role+'.raw'),case)
                channel.query_sent=True
                raw=(root/(role+'.raw')).read_bytes()
                # Captured banners preceded arming, so parse line-by-line until
                # each identity is known, then replay the remaining raw stream.
                position=0
                while channel.banner is None:
                    end=raw.find(b'\n',position);require(end>=0,'Missing identity banner')
                    channel.receive(raw[position:end+1]);position=end+1
                channel.arm_sent=True
                channel.receive(raw[position:]);require(channel.complete,'Incomplete transcript')
                parsed[role]=channel
                channel.stream.close()
        require(parsed['host'].event_end_count==len(parsed['host'].events),'Host event end count mismatch')
        header,payload=D.read_capture(root/'recorder.raw')
        report.update(evaluate(case,parsed['host'].result,parsed['controller'].result,
                              parsed['controller'].transport_result,parsed['host'].events,header,payload))
        report['case_id']=name
    except Exception as exc:report['error']=str(exc)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open('x') as f:json.dump(report,f,indent=2);f.write('\n')
    print(report['status'],a.output)
    return int(report['status']!='passed_recorded_functional_checks')
if __name__=='__main__':raise SystemExit(main())
