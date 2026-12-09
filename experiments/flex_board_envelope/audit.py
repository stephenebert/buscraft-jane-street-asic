#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit public edges, transport, ownership and delayed views; no compiler imports."""
import argparse
import bisect
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.board_envelope.audit_v2 import (decode,signature,expected_frames,
    transitions,line_delay,electrical_profile,timing)
from experiments.asic_board_loader.flex_audit import routing_frames
from experiments.spi_recovery.audit import decode_uart


def read(path):return json.loads(Path(path).read_text())
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def require(condition,message):
    if not condition:raise ValueError(message)
def save(path,value):Path(path).write_text(json.dumps(value,indent=2,sort_keys=True)+'\n')


class UartTrace:
    def __init__(self,rows):
        self.rows=[dict(time_ns=r['t_ps']/1000,pins=r['uio_out'],oe=r['uio_oe']) for r in rows]
        self.times=[r['time_ns'] for r in self.rows]
    def at(self,t):return self.rows[max(0,bisect.bisect_right(self.times,t)-1)]
    def between(self,start,end):return self.rows[bisect.bisect_left(self.times,start):bisect.bisect_right(self.times,end)]


def uart_edges(rows,pin):
    result=[]
    for row in rows:
        value=[row['uio_out']>>pin&1,row['uio_oe']>>pin&1]
        if not result or result[-1][1:]!=value:result.append([row['t_ps'],*value])
    return result


def transport(rows,expected,engine,alone):
    pending={};low={};memory={0:[],1:[]};starts=[];acks=0
    for before,row in zip(rows,rows[1:]):
        if not row['rst_n'] or not before['rst_n']:pending.clear();continue
        if not (before['uo_out']^row['uo_out'])&1:continue
        acks+=1;ui=row['ui_in'];e=ui>>3&1;t=ui>>1&3;n=ui>>4
        require(row['uo_out']&1==ui&1,'unmatched acknowledgement')
        require(row['clk']==1,'ACK outside clock-high observation')
        if t==0:pending[e]=[n,None]
        elif t==1:pending[e][1]=n
        elif t==2:
            lo,hi=pending.pop(e);require(hi is not None,'partial command');value=lo|(hi<<4)
            if n==1:low[e]=value
            elif n==2:memory[e].append(low.pop(e)|(value<<8))
            elif n==3 and value==2:memory[e]=[];low.pop(e,None)
            elif n==3 and value==1:starts.append(e)
    require(memory[engine]==expected['trigger'] and memory[1-engine]==expected['uart'],'loaded image mismatch')
    require(starts==([1-engine] if alone else [engine,1-engine]),'START command inventory differs')
    routes=routing_frames(rows)
    mapping=[2,0,5,3] if engine==0 else [6,4,1,7]
    uart=1 if engine==0 else 3
    wanted=[dict(engine=0,pin_mapping=[0]*4,writable_mask=0),dict(engine=1,pin_mapping=[0]*4,writable_mask=0),
            dict(engine=engine,pin_mapping=mapping,writable_mask=4),
            dict(engine=1-engine,pin_mapping=[uart,mapping[0],mapping[1],0],writable_mask=1)]
    require(routes['route_commit_records']==wanted and routes['route_entries_read_back']==16,'route/readback inventory differs')
    return dict(acknowledged_frames=acks,loaded_words={str(k):len(v) for k,v in memory.items()},**routes)


def audit_case(folder,spec,profile,plan,programs):
    case=read(folder/'case.json');meta=read(folder/'observed.json')
    with (folder/'trace.csv').open() as handle:rows=[{k:int(v) for k,v in r.items()} for r in csv.DictReader(handle)]
    require(rows and rows[0]['t_ps']==0,'missing origin')
    require(all(a['t_ps']<b['t_ps'] for a,b in zip(rows,rows[1:])),'unordered/duplicate times')
    require(rows[-1]['t_ps']==meta['trace_end_ps']==meta['bus_epoch_ps']+spec['duration_ps']+2,'truncated trace')
    require((meta['bus_epoch_ps']+meta['origin_ps'])%50000==0,'bus epoch not at documented clock edge')
    engine=case['engine'];alone=case['alone'];epoch=meta['bus_epoch_ps']
    require(meta['engine']==engine and meta['alone']==int(alone),'case metadata disagrees')
    mapping=[2,0,5,3] if engine==0 else [6,4,1,7];uart=1 if engine==0 else 3
    event_pin=mapping[2];allowed=(1<<uart)|(0 if alone else 1<<event_pin)
    for row in rows:
        require(all(row[k] in (0,1) for k in ['sda_asic','scl_asic','sda_mcp','scl_mcp','event','gpio_recognized','rst_n','ena','clk']),'invalid binary line')
        require(all(0<=row[k]<256 for k in ['ui_in','uio_in','uo_out','uio_out','uio_oe']),'invalid byte port')
        require(row['event']==((row['uio_out']&row['uio_oe'])>>event_pin&1),'event pin binding')
        external=255&~((1<<mapping[0])|(1<<mapping[1]))
        external|=row['sda_asic']<<mapping[0]|row['scl_asic']<<mapping[1]
        require(row['uio_in']==((row['uio_out']&row['uio_oe'])|(external&~row['uio_oe'])),'resolved input binding')
        if row['stage']==1:
            require(row['uio_oe']&~allowed==0,'unintended/shared-input drive')
        if row['t_ps']>=epoch:
            require(row['uio_oe']==allowed,'required drive missing')
            require(row['rst_n']==row['ena']==1,'reset/enable changed')
            require((row['uo_out']&0xe0)==(0 if alone else 0x20),'trigger status invalid')
    public=transport(rows,programs,engine,alone)
    prior=[r for r in rows if r['t_ps']<=epoch][-1]
    bus=[dict(prior,t_ps=0)]+[dict(r,t_ps=r['t_ps']-epoch) for r in rows if r['t_ps']>epoch]
    require(transitions(bus,'drive')==[(t+1,v) for t,v in spec['events'][1:]],'intentions differ')
    for pin,bit in [('sda',0),('scl',1)]:
        edges=[(b['t_ps'],b['drive']>>bit&1) for a,b in zip(bus,bus[1:]) if (a['drive']^b['drive'])&(1<<bit)]
        for view in ['asic','mcp']:
            require(transitions(bus,pin+'_'+view)==[(t+line_delay(profile,pin,view,level),level) for t,level in edges], 'receiver edge delay mismatch '+pin+' '+view)
    events=transitions(bus,'event');gpio=transitions(bus,'gpio_recognized')
    require(events==[] if alone else len(events)==1 and events[0][1]==1,'unexpected event count')
    require(gpio==[(t+profile['output_ps']+plan['mcp_gpio_delay_ps'],v) for t,v in events],'GPIO projection delay mismatch')
    frames={};timings={}
    for view in ['asic','mcp']:
        frames[view]=decode([dict(t_ps=r['t_ps'],sda=r['sda_'+view],scl=r['scl_'+view]) for r in bus])
        require([signature(f) for f in frames[view]]==expected_frames(spec['history']),'decoded traffic differs '+view)
        timings[view]=timing(bus,view)
    event=None
    if not alone:
        pulse=frames['mcp'][-1]['pulses'];lower,upper=pulse[20]['fall_ps'],pulse[21]['rise_ps']
        require(lower<gpio[0][0]<upper,'event outside intended data window')
        irq=events[0][0]+profile['output_ps']+plan['mcp_irq_delay_ps']
        require(irq<pulse[25]['fall_ps'],'IRQ projection after flag byte')
        event=dict(core_output_ps=events[0][0],gpio_ps=gpio[0][0],window_ps=[lower,upper],gpio_margin_ps=upper-gpio[0][0],irq_margin_ps=pulse[25]['fall_ps']-irq)
    rc=electrical_profile(profile)
    electrical=rc['rc_gate_passed'] and all(v['passed'] for v in timings.values())
    uart_result=decode_uart(UartTrace(rows),uart,rows[-1]['t_ps']/1000)
    require(uart_result['passed'],'UART decode failure: '+str(uart_result['issues']))
    return dict(functional_passed=True,electrical_passed=electrical,rc=rc,timing=timings,event=event,
        uart=uart_result,public_loader=public,rows=len(rows),uart_edges=uart_edges(rows,uart)),rows


def audit(output):
    output=Path(output);source=output/'source'
    manifest=read(output/'source-manifest.json')
    require(all(sha(source/name)==digest for name,digest in manifest.items()),'source snapshot changed')
    require(manifest['experiments/flex_board_envelope/audit.py']==sha(__file__),'auditor not frozen')
    plan=read(source/'experiments/flex_board_envelope/plan.json')
    require(sha(source/'experiments/flex_board_envelope/plan.json')==read(source/'experiments/flex_board_envelope/plan-freeze.json')['plan_sha256'],'plan freeze mismatch')
    require(plan['engines']==[0,1] and plan['histories']==['target','short_then_target'] and plan['phases_ps']==[0,25000,37500],'matrix changed')
    require([p['id'] for p in plan['profiles']]==['nominal','loaded','over_capacitance'],'profiles changed')
    summary=read(output/'execution-summary.json');require(summary['status']=='executed' and summary['main_histories']==summary['uart_references']==72,'incomplete execution')
    specs=read(output/'stimuli.json');programs=read(output/'programs.json')
    require([(s['history'],s['phase_ps']) for s in specs]==[(h,p) for h in plan['histories'] for p in plan['phases_ps']],'stimulus inventory differs')
    receipt_map={r['directory']:r for r in read(output/'executions.json')}
    require(len(receipt_map)==len(read(output/'executions.json'))==144,'execution receipt inventory differs')
    results=[];raw={};failures=[];expected_dirs=set()
    for profile in plan['profiles']:
      for kind in plan['implementations']:
       for engine in plan['engines']:
        for spec in specs:
         for alone in [False,True]:
            relative=profile['id']+'-'+kind+'/e'+str(engine)+'-'+spec['id']+('-alone' if alone else '')
            expected_dirs.add(relative);folder=output/relative
            try:
                receipt=receipt_map[relative]
                require(receipt['returncode']==0 and receipt['log_sha256']==sha(folder/'simulation.log') and receipt['trace_sha256']==sha(folder/'trace.csv') and receipt['observed_sha256']==sha(folder/'observed.json'),'execution artifact mismatch')
                result,rows=audit_case(folder,spec,profile,plan,programs)
                require(result['electrical_passed']==profile['expected_electrical_pass'],'electrical expectation mismatch')
                raw[relative]=rows
                results.append(dict(directory=relative,**result))
            except (ValueError,AssertionError,KeyError,IndexError,OSError) as error:
                failures.append(dict(directory=relative,error=str(error)))
    require(set(receipt_map)==expected_dirs,'extra/missing execution')
    by_name={r['directory']:r for r in results};comparisons=[];uart_comparisons=[]
    for relative,rows in raw.items():
        if '-rtl/' in relative:
            other=relative.replace('-rtl/','-routed/')
            equal=rows==raw.get(other);comparisons.append(dict(rtl=relative,routed=other,exact_public_rows=equal))
            if not equal:failures.append(dict(directory=relative,error='RTL/routed public trace difference'))
        if not relative.endswith('-alone'):
            other=relative+'-alone'
            equal=by_name[relative]['uart_edges']==by_name.get(other,{}).get('uart_edges')
            uart_comparisons.append(dict(main=relative,reference=other,exact_latch_oe_edges=equal))
            if not equal:failures.append(dict(directory=relative,error='UART/reference difference'))
    main=[r for r in results if not r['directory'].endswith('-alone')]
    return dict(schema='flex-board-envelope-audit-v1',passed=not failures and len(results)==144,
      main_counts=dict(total=len(main),accepted=sum(r['electrical_passed'] for r in main),electrically_rejected=sum(not r['electrical_passed'] for r in main)),
      failures=failures,results=results,rtl_routed_comparisons=comparisons,uart_reference_comparisons=uart_comparisons,
      scope='Synthetic line-delay sensitivity only; no SDF, pad, analog, physical board, Linux scheduling or silicon qualification.')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);args=parser.parse_args()
    result=audit(args.output);save(args.output/'audit.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ['results','rtl_routed_comparisons','uart_reference_comparisons']},indent=2))
    raise SystemExit(0 if result['passed'] else 1)
