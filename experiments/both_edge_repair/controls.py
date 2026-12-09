# SPDX-License-Identifier: Apache-2.0
"""Independent chronological snapshot oracle plus exact compiled C lifecycle checks."""
import hashlib
import itertools
import json
from pathlib import Path
import shutil
import subprocess

HERE=Path(__file__).resolve().parent


def run(output):
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    cases=[]
    for pin,orig,cap,gpio,owned,mode,low in itertools.product(range(16),range(2),range(2),range(2),range(2),('rise','fall','both','none'),range(2)):
        bit=1<<pin;flags=bit if owned else 1<<((pin+1)%16)
        rise=bit if mode in ('rise','both') else 0;fall=bit if mode in ('fall','both') else 0
        sequence=[orig,cap,gpio] if owned else [orig,gpio]
        events=[(pin,b^low) for a,b in zip(sequence,sequence[1:]) if a!=b and (rise if b else fall)]
        cases.append(dict(name=f'p{pin}-O{orig}C{cap}G{gpio}-f{owned}-{mode}-low{low}',
            args=['N',orig*bit,flags,cap*bit,0,0,gpio*bit,rise,fall,0,low],cached=gpio*bit,reads=5,events=events))
    def add(name,args,cached,reads,events):cases.append(dict(name=name,args=args,cached=cached,reads=reads,events=events))
    for fail in range(1,6):add(f'read-failure-{fail}',['N',0,1,1,0,0,0,1,1,fail,0],0,fail,[])
    add('complete-pulse-first',['N',0,1,1,0,0,0,1,1,0,0],0,5,[(0,1),(0,0)])
    add('second-flagged-fall-no-duplicate',['K',999,1,0,0,0,0,1,1,0,0],0,5,[])
    add('zero-INTF-stale-cap',['K',999,0,1,0,0,0,1,1,0,0],0,1,[])
    add('persistent-first',['N',0,1,1,0,0,1,1,1,0,0],1,5,[(0,1)])
    add('later-fall',['K',999,1,0,0,0,0,1,1,0,0],0,5,[(0,0)])
    add('repeat-level-no-duplicate',['K',999,1,0,0,0,0,1,1,0,0],0,5,[])
    add('two-owned-pulses',['N',0,0x101,0x101,0,0,0,0x101,0x101,0,0],0,5,[(0,1),(0,0),(8,1),(8,0)])
    add('unflagged-pulse-not-inferred',['N',0,1,3,0,0,0,3,3,0,0],0,5,[(0,1),(0,0)])
    add('unflagged-current-change',['N',0,1,3,0,0,2,3,3,0,0],2,5,[(0,1),(0,0),(1,1)])
    add('level-high-preserved',['N',0,1,1,1,0,1,0,0,0,0],1,5,[(0,1)])
    for source,dest in [('driver_irq.c','driver_irq.inc'),('cdev_event_level.c','cdev_event_level.inc'),('control_harness.c','harness.c')]:shutil.copy2(HERE/source,output/dest)
    command=['cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-parameter',str(output/'harness.c'),'-o',str(output/'control')]
    proc=subprocess.run(command,capture_output=True,text=True);(output/'compile.log').write_text(proc.stdout+proc.stderr);proc.check_returncode()
    proc=subprocess.run([str(output/'control')],input=''.join(' '.join(map(str,c['args']))+'\n' for c in cases),capture_output=True,text=True)
    (output/'raw.txt').write_text(proc.stdout);(output/'stderr.txt').write_text(proc.stderr);proc.check_returncode()
    rows=proc.stdout.splitlines();failures=[]
    if len(rows)!=len(cases):raise ValueError('control reply inventory')
    for case,row in zip(cases,rows):
        expected=' '.join(map(str,[case['cached'],case['reads'],len(case['events']),len(case['events'])*4]))+''.join(f' {p}:{level}' for p,level in case['events'])
        if row!=expected:failures.append(dict(name=case['name'],expected=expected,actual=row))
    report=dict(schema='both-edge-compiled-controls-v1',status='passed' if not failures else 'failed',cases=len(cases),failures=failures,
        scope='exact candidate driver/core C fragments with register, task and lock mocks; independent sequence oracle, not Linux or bus simulation',
        core_controls='null fallback, live value behavior, callback errors/invalid level/no chip, active-low, immutable multi-action metadata, wrong owner/pin and after-dispatch invalidation',
        command=command,source_sha256={name:hashlib.sha256((output/name).read_bytes()).hexdigest() for name in ('driver_irq.inc','cdev_event_level.inc','harness.c')})
    (output/'cases.json').write_text(json.dumps(cases,indent=2)+'\n');(output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report
