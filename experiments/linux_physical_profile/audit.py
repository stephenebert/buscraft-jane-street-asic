# SPDX-License-Identifier: Apache-2.0
"""Observe real wire configuration and actual kernel outcomes for three runs."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.linux_integration.audit import frames, loader, check_device_effects, require


def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def observe(obs, console, variant):
    require(obs['finished'] and obs['failure'] is None, 'incomplete bridge')
    rows=obs['pin_rows']; require(len(rows)>100, 'missing pins')
    require(all(b['t_ps']>a['t_ps'] for a,b in zip(rows,rows[1:])), 'timestamp order')
    for r in rows:
        require(r['sda']==(r['uio_in']>>4&1) and r['scl']==(r['uio_in']>>5&1), 'bus aliases')
        require(r['gpa0']==(r['uio_in']>>6&1) and r['irq_n']==(r['uio_in']>>7&1), 'event aliases')
        require(not (r['uio_oe']&0xb0), 'ASIC bus drive')
        require(r['scl']==(r['controller_drive']>>1&1), 'SCL source')
        require(r['sda']==(r['controller_drive']&1)&int(not r['peer_sda_low']), 'SDA source')
        if r['uio_oe']&0x40: require(r['gpa0']==(r['uio_out']>>6&1), 'P2 source')
        if r['armed']: require(r['rst_n']==r['ena']==1 and not r['uo_out']&0xc0, 'armed fault/reset')
    image,ack=loader(rows)
    require(image==obs['program_words'] and len(image)==64, 'public firmware')
    require(ack<=obs['arm_completed_ps'], 'late loader')
    require(len({(r['ui_in'],r['uio_in']&15) for r in rows if r['armed']})==1, 'loader activity after arm')
    decoded=frames(rows); check_device_effects(rows,decoded)
    configured={};pointer=None;late_reads=[]
    for f in decoded:
        require(all(p['fall']-p['rise']==5_000_000 for p in f['pulses']), 'functional100kHz period')
        require(f['bytes'][0] in [0x40,0x41], 'wrong device')
        if f['bytes'][0]==0x40:
            pointer=f['bytes'][1]
            if f['end']<obs['armed_ps']:
                for i,v in enumerate(f['bytes'][2:]):configured[pointer+i]=v
        elif f['begin']>obs['arm_completed_ps'] and pointer==14:
            late_reads.append(f)
    require(configured.get(0)==configured.get(1)==0x7f, 'output-only pins not configured')
    require(configured.get(20)==configured.get(21)==0, 'output-only latches not low')
    require(configured.get(4)==1 and configured.get(5)==0 and configured.get(8)==0, 'GPA0 interrupt configuration')
    require(configured.get(10)==8, 'push-pull IRQ configuration changed')
    require(late_reads and late_reads[0]['bytes']==[0x41,0,0], 'initial empty INTF read')
    rises=[b['t_ps'] for a,b in zip(rows,rows[1:]) if not a['gpa0'] and b['gpa0']]
    require(len(rises)==1, 'stimulus count')
    pulses=late_reads[0]['pulses']
    require(pulses[20]['fall']<rises[0]<pulses[21]['rise'], 'stimulus not in INTFB window')
    requests=[r['payload'] for r in obs['rpc'] if r['direction']=='request']
    replies=[r['payload'] for r in obs['rpc'] if r['direction']=='reply']
    require([r['id'] for r in requests]==[r['id'] for r in replies]==list(range(1,len(requests)+1)), 'RPC sequence')
    for tag,items in [('LI_REQUEST ',requests),('LI_RESPONSE ',replies)]:
        require([json.loads(l[len(tag):]) for l in console.splitlines() if l.startswith(tag)]==items,'kernel/bus transcript')
    summary=obs['guest_summary']
    require([json.loads(l[len('LI_SUMMARY '):]) for l in console.splitlines() if l.startswith('LI_SUMMARY ')]==[summary], 'kernel summary mismatch')
    require('PHYSICAL_PROFILE GPIO7=output-low GPIO15=output-low' in console and 'LI_COMPLETE' in console and 'reboot: Power down' in console and 'LI_ERROR' not in console, 'incomplete guest')
    require(summary['probe_ok']==1 and summary['protocol_errors']==0 and summary['shared_services']==1, 'kernel setup failure')
    require(summary['notifications']==int(variant=='complete_fix'), 'event count')
    require(summary['event_ids']==(2 if variant=='complete_fix' else 0), 'event kind')
    require(summary['post_read_done']==int(variant!='race_fix'), 'mutex outcome')
    require(summary['irq_level']==int(variant=='race_fix'), 'pending level')
    require(summary['parent_irqs']>=(2 if variant=='complete_fix' else 1), 'missing IRQ')
    if variant=='race_fix': require('LI_POST_READ_BLOCKED' in console and 'mcp23s08_get+0x28/0x80' in console and 'State:\tD (disk sleep)' in console,'real mutex stack absent')
    else: require('LI_POST_READ result=0' in console,'read absent')
    return dict(variant=variant,iodir=0x7f7f,olat=0,iocon=8,events=summary['notifications'],
                post_read_done=summary['post_read_done'],parent_irqs=summary['parent_irqs'],stimulus_ps=rises[0],frames=len(decoded))


def audit(directory):
    d=Path(directory);suite=json.loads((d/'execution-summary.json').read_text())
    require(suite['status']=='executed' and suite['sources_unchanged'], 'execution incomplete')
    for n,h in json.loads((d/'source-manifest.json').read_text()).items():
        require(digest(d/'sources'/n)==h, 'snapshot mismatch')
    require({r['variant'] for r in suite['cases']}=={'old','race_fix','complete_fix'} and len(suite['cases'])==3,'matrix incomplete')
    results=[]
    for ex in suite['cases']:
        c=d/(ex['variant']+'-late')
        require(ex['condition']=='late' and ex['simulator_passed'] and ex['qemu_exit']==ex['simulator_exit']==0 and not ex['infrastructure_error'], 'execution failed')
        for file,key in [('rootfs/guest','guest_sha256'),('rootfs/kernel_fixture.ko','fixture_sha256'),('initramfs.cpio.gz','initramfs_sha256')]:
            require(digest(c/file)==ex[key], 'binary mismatch')
        r=observe(json.loads((c/'wire/observations.json').read_text()),(c/'console.log').read_text(),ex['variant'])
        r['evidence']={n:digest(c/n) for n in ['console.log','wire/observations.json','execution.json']}
        results.append(r)
    return dict(status='passed',cases=results,scope='Real Linux driver and output-only pin configuration; functional RTL coupling, not Pi execution or continuous-clock host timing.')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    report=audit(a.directory);a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
