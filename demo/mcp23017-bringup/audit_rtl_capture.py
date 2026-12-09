#!/usr/bin/env python3
"""Independent recorder reconstruction of the portable C/public-wrapper run.

Digital recorded pins, not physical capture or emulated RP2040 instructions.
"""
import argparse
import hashlib
import json
from pathlib import Path
import decode_capture as D
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
REQUIRED_SOURCES = ('demo/mcp23017-bringup/run_rtl.py', 'demo/mcp23017-bringup/host.c', 'demo/mcp23017-bringup/host.h', 'demo/mcp23017-bringup/effect_session.c', 'demo/mcp23017-bringup/effect_session.h', 'demo/mcp23017-bringup/generate_program.py', 'demo/mcp23017-bringup/rtl_bridge.c', 'demo/mcp23017-bringup/test_host_rtl.py', 'demo/mcp23017-bringup/controller_linux.c', 'demo/mcp23017-bringup/controller_linux.h', 'demo/mcp23017-bringup/controller_generate.py', 'demo/mcp23017-bringup/controller_bringup_main.c', 'experiments/mcp23017_effect_firmware.py', 'experiments/mcp23017_debugfs_source.py', 'experiments/mcp23x17_source.py', 'tools/protocol_program.py', 'tools/uart_program.py', 'src/project.v', 'src/programmable_output.v', 'test/test_eeprom_breakpoint.py', 'test/test_programmable_output.py', 'fpga/ulx3s-mcp/ulx3s_mcp_io.v', 'fpga/ulx3s-mcp/tb_mcp_wrapper.v')
EXPECTED_CASES = {'old_clear_paired': {'id': 'old_clear_paired', 'fixed': False, 'policy': 1, 'mask': 3}, 'old_clear_single': {'id': 'old_clear_single', 'fixed': False, 'policy': 1, 'mask': 1}, 'old_preserve_paired': {'id': 'old_preserve_paired', 'fixed': False, 'policy': 2, 'mask': 3}, 'old_preserve_single': {'id': 'old_preserve_single', 'fixed': False, 'policy': 2, 'mask': 2}, 'fixed_clear_paired': {'id': 'fixed_clear_paired', 'fixed': True, 'policy': 1, 'mask': 3}, 'fixed_clear_single': {'id': 'fixed_clear_single', 'fixed': True, 'policy': 1, 'mask': 1}, 'fixed_preserve_paired': {'id': 'fixed_preserve_paired', 'fixed': True, 'policy': 2, 'mask': 3}, 'fixed_preserve_single': {'id': 'fixed_preserve_single', 'fixed': True, 'policy': 2, 'mask': 2}, 'stale_paired': {'id': 'stale_paired', 'policy': 1, 'mask': 3, 'stale': 1, 'error': 9}, 'stale_single': {'id': 'stale_single', 'policy': 1, 'mask': 1, 'stale': 1, 'error': 9}, 'capture_loss': {'id': 'capture_loss', 'policy': 1, 'mask': 3, 'loss': True, 'error': 7}, 'ack_timeout': {'id': 'ack_timeout', 'policy': 1, 'mask': 3, 'ack_stuck': True, 'error': 3}, 'stopped_host': {'id': 'stopped_host', 'policy': 1, 'mask': 3, 'stall': 14000, 'error': 2}, 'slower_hal': {'id': 'slower_hal', 'policy': 1, 'mask': 3, 'fixed': True, 'word_cost': 4, 'gpio_cost': 20}, 'no_event': {'id': 'no_event', 'policy': 1, 'mask': 3, 'fixed': True, 'input': 0}, 'no_dump': {'id': 'no_dump', 'policy': 1, 'mask': 3, 'dump': 0}, 'old_no_event': {'id': 'old_no_event', 'policy': 1, 'mask': 3, 'input': 0}, 'fixed_no_dump': {'id': 'fixed_no_dump', 'policy': 1, 'mask': 3, 'fixed': True, 'dump': 0}}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def require(v,message):
    if not v:raise ValueError(message)
def normal(trace,raw):
    spec=trace['spec'];host=trace['report']['host'];controller=trace['report']['controller']
    header=dict(profile='recorder8',sample_hz=10000000,sample_bits=8,sample_base_gpio=0,probe_ratio={})
    decoded=D.decode_samples(header,raw)
    result=D.check_effects(decoded,raw,event=bool(spec.get('input',1)),policy=int(spec['policy']==1))
    actual=trace['controller_results']
    require(result['reads']==[{'register':r['register'],'bytes':r['bytes']} for r in actual], 'Wire/controller bytes differ')
    pending=bool(spec.get('input',1));want=[];irq_after_dump=pending
    dump=spec.get('dump',1)
    sequence=([14] if spec.get('fixed') else [14,16]) if dump else []
    sequence += [14,16,18]
    for index,reg in enumerate(sequence):
        data=[int(pending) if reg==14 else int(bool(spec.get('input',1))),0]
        if reg in (16,18) and spec['policy']==1:pending=False
        want.append(dict(register=reg,bytes=data,acks=[0,0,0],irq_pending=int(pending)))
        if index==(0 if spec.get('fixed') else 1) and dump:irq_after_dump=pending
    expected=int(spec.get('input',1) and (spec.get('fixed') or not dump or spec['policy']==2))
    require(actual==want,'Unexpected source-grounded wire read sequence/effects')
    require(controller['complete']==1 and controller['error']==0 and controller['delivered']==expected and
            controller['final_irq']==int(pending) and controller['initial_irq']==int(bool(spec.get('input',1))) and
            controller['after_dump_irq']==int(irq_after_dump) and controller['read_count']==len(want),
            'Controller summary disagrees with bounded case')
    require(host['error']==0 and host['model_error']==0 and host['transfers']==len(want) and
            host['commits']==2*len(want) and host['pending']==int(pending) and host['elapsed_us']<10000,
            'Host summary disagrees with wire completion')
    done=decoded['signals']['done']['rising_samples'][0]
    probe=[i for i in decoded['signals']['probe']['rising_samples'] if i<done]
    require(len(probe)>100 and all(b-a==10 for a,b in zip(probe,probe[1:])), 'Digital recorder clock ratio differs')
    return dict(result,expected_delivered=expected,wire_reads=len(want),recorded_samples=len(raw))
def fault(trace,raw):
    spec=trace['spec'];h=trace['report']['host'];events=trace['events']
    require(h['error']==spec['error'],'Unexpected failure code')
    aborts=[e for e in events if e['kind']==8]
    require(aborts,'Missing before-cleanup abort record')
    controller=trace['report']['controller']
    if spec['id']=='ack_timeout':
        require(controller is None and not raw and trace['capture_origin_cycle'] is None,
                'Pretrigger fault must not invent a controller run or capture')
        require(all(h[k]==0 for k in ('commands','transfers','commits','pending','generation')),
                'Pretrigger fault reports completed work')
        return dict(status='passed_declared_fault_checks',host_error=h['error'],controller_started=False)
    require(h['transfers']==1 and h['commits']==2 and h['pending']==1 and h['selected']==0,
            'Fault host summary claims unexpected completed effects')
    require(controller['error']==3 and controller['complete']==0 and controller['delivered']==0 and
            controller['initial_irq']==1,'Fault controller fabricated completion/notification')
    expected_count=2 if spec['id']=='stopped_host' else 3
    require(controller['read_count']==expected_count,'Wrong controller continuation after failure')
    final=int(spec['id']=='stopped_host')
    require(controller['final_irq']==final and controller['after_dump_irq']==final,
            'Wrong IRQ sampling after actual timeout/reset continuation')
    expected=[dict(register=14,bytes=[1,0],acks=[0,0,0],irq_pending=1)]
    if spec['id']!='stopped_host':
        expected.append(dict(register=16,bytes=[255,255],acks=[0,0,0],irq_pending=0))
    require(trace['controller_results']==expected,'Unexpected pin-derived failure continuation')
    commits=[e for e in events if e['kind']==9]
    require([e['value'] for e in commits]==[1|(14<<16),(14<<16)|(1<<24)],'Fault committed a disputed byte')
    for kind in (5,6):
        require([e['value'] for e in events if e['kind']==kind]==[e['value'] for e in commits],
                'Fault granted or launched an uncommitted disputed byte')
    require(bool(raw) and len(raw)<=160000,'Missing or oversized fault capture')
    origin=trace['capture_origin_cycle'];cut=max(0,(aborts[0]['rtl_cycle']-origin)//2-1)
    require(all(v&128 for v in raw[:cut]),'Reset preceded recorded abort')
    if spec['id']!='stopped_host':
        require(all(not(v&32) for v in raw[:cut]),'IRQ cleared before failure refusal')
    wire=D.decode_i2c(raw,100)
    completed=[seg for seg in wire['segments'] if seg.get('direction')=='read' and len(seg['bytes'])==3]
    require(bool(completed) and [b['value'] for b in completed[0]['bytes']]==[65,1,0],
            'Initial unconsumed INTF read missing from fault capture')
    if spec.get('stale'):
        proposal=next(e for e in reversed(events) if e['kind']==4)
        require(h['model_error']==3 and h['generation']==3,'Stale generation not rejected')
        require(not any(e['kind'] in (5,6,9) and e['rtl_cycle']>proposal['rtl_cycle'] for e in events),
                'Stale choice was granted, launched or committed')
        require(not any(e['level']==1 and e['reset']==1 for e in trace['irq_edges']), 'IRQ cleared before stale abort')
        require(not(aborts[0]['pads']&4),'IRQ pending state missing at abort')
    if spec['id']=='stopped_host':
        require(trace['watchdog_cycle'] is not None and trace['watchdog_cycle']<aborts[0]['rtl_cycle'],
                'Hardware watchdog did not precede late software cleanup')
    return dict(status='passed_declared_fault_checks',host_error=h['error'])
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--experiment',type=Path,required=True);ap.add_argument('--output',type=Path,required=True)
    args=ap.parse_args();out=args.output;require(not out.exists(),'Output exists')
    report=dict(schema='mcp23017-board-recorder-audit-v1',status='failed',physical_measurement=False,
                sources={p.name:sha(p) for p in [Path(__file__),HERE/'decode_capture.py']},cases=[])
    try:
        root=args.experiment.resolve();run=json.loads((root/'report.json').read_text())
        require(run['status']=='passed','Run is incomplete or failed')
        report['experiment_report_sha256']=sha(root/'report.json')
        for name,digest in run['artifact_sha256'].items():
            path=(root/name).resolve();require(path.is_relative_to(root),'Artifact path escape')
            require(sha(path)==digest,'Artifact changed: '+name)
        require(set(run['source_sha256'])==set(REQUIRED_SOURCES),'Missing or changed source inventory')
        for name,digest in run['source_sha256'].items():
            source=(root/'source'/name).resolve();require(source.is_relative_to(root/'source'),'Source path escape')
            require(sha(source)==digest,'Source snapshot changed: '+name)
        cases=run['metrics']['cases'];require(len(cases)==18 and {c['id'] for c in cases}==set(EXPECTED_CASES),'Unexpected matrix')
        needed={name+ext for name in EXPECTED_CASES for ext in ('.json','.raw')}
        needed|={'source/'+name for name in REQUIRED_SOURCES}
        needed|={'metrics.json','results.xml','libmcp_host.so','mcp23017_program.h','controller-source/manifest.json'}
        require(needed<=set(run['artifact_sha256']),'Unbound consumed artifacts')
        for case in cases:
            name=case['id'];path=root/(name+'.json');trace=json.loads(path.read_text());raw=root/(name+'.raw')
            require(trace['spec']==EXPECTED_CASES[name] and not trace['errors'],'Trace specification or internal error')
            require(case['passed'] is True and case['report']==trace['report'],'Metric and trace reports disagree')
            result=normal(trace,raw.read_bytes()) if 'error' not in trace['spec'] else fault(trace,raw.read_bytes())
            report['cases'].append(dict(id=name,trace_sha256=sha(path),raw_sha256=sha(raw),result=result))
        report['status']='passed'
    except Exception as exc:
        report['error']=str(exc);raise
    finally:
        out.parent.mkdir(parents=True,exist_ok=True)
        with out.open('x') as f:json.dump(report,f,indent=2);f.write('\n')
    print('PASS independent recorder audit:',out)
if __name__=='__main__':main()
