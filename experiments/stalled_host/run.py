#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Freeze and run the stalled-host RTL gate in a local offline CPU container."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.short_pulse_comparison.run import sha,save,copy,docker,RUNTIME,RTL,BASELINE
HERE='experiments/stalled_host'
CASES={
 'fast': [100,300,500], 'early-long':[12000,13000,14000],
 'late-short':[1000,14000,15000], 'never':[-1,-1,-1],
 'after-progress':[1000,-1,-1], 'late-disconnect':[1000,14500,-1],
 'partial-late':[1000,14500,-1], 'late-reply':[1000,14500,17000]}
ARMS=['flex-v3','tempo-native','tempo-deadline']


def prepare(args):
    if args.phase == 'measured':
        assert args.arms == ARMS and args.cases == list(CASES), 'measured gate must include all arms and cases'
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    preserved={n:sha(ROOT/n) for n in RTL}
    for n,digest in preserved.items():
        assert digest==__import__('hashlib').sha256(subprocess.check_output(['git','show',BASELINE+':'+n],cwd=ROOT)).hexdigest()
    for prefix in ('preinit_','short_pulse','spi_recovery'):
        for p in (ROOT/'results').glob(prefix+'*'):
            if p.is_file():preserved[str(p.relative_to(ROOT))]=sha(p)
    z='build/routing-final-package-01/protocol-emulator-flex-v3-39baefd6d366.zip'
    if (ROOT/z).exists():
        assert sha(ROOT/z)=='d7e6675fb0837b4dd650025b5cd2ba1ab12f6e312deb533230bb3ace84021d85'
        preserved[z]=sha(ROOT/z)
    save(output/'preservation-before.json',preserved)
    names=RTL+['tools/protocol_program.py','tools/hardware_profile.py',
        'experiments/short_pulse_comparison/run.py','experiments/short_pulse_comparison/tempo_program.py',
        'experiments/robust_trigger/source-lock.json','docs/archive/plans/stalled-host-plan.md','LICENSE']
    names += [str(p.relative_to(ROOT)) for p in (ROOT/HERE).iterdir() if p.suffix in ('.py','.v') or p.name=='README.md']
    for name in names:copy(ROOT/name,output/'source'/name)
    lock=json.loads((ROOT/'experiments/robust_trigger/source-lock.json').read_text())
    for name,identity in lock['files'].items():
        rel=name.removeprefix('protocol_emulator/')
        assert sha(args.tempo_root/rel)==identity['sha256'],name
        copy(args.tempo_root/rel,output/'source/vendor'/rel)
    matrix=[]
    for arm in args.arms:
        if arm=='flex-v3':
            from experiments.stalled_host.flex_program import firmware
            fw=firmware()
        else:
            from experiments.stalled_host.tempo_program import firmware
            fw=firmware('per_wait' if arm=='tempo-native' else 'deadline',args.tempo_root)
        folder=output/arm;folder.mkdir()
        for label,engine in zip(('uart','pulse'),fw['engines']):
            (folder/(label+'.hex')).write_text(''.join(f'{w:06x}\n' for w in engine['words']))
        save(folder/'firmware.json',fw)
        for case in ['isolated']+args.cases:
            values=CASES.get(case,[-1,-1,-1])
            spec=dict(id=arm+'/'+case,arm=arm,case=case,isolated=case=='isolated',
                responses_ps=[n*1000000 if n>=0 else -1 for n in values],
                partial_stage=3 if case=='partial-late' else 0,
                expected_success=case in ('fast','early-long','late-short'),
                observe_begin_ps=100000000,runtime_end_ps=50000000000,
                deadline_min_ps=16000000000,deadline_max_ps=16100000000,
                uart_bit_ps=6400000,uart_byte=85,expected_bytes=[160,0,90],
                event_tolerance_ps=500000,stop_event_tolerance_ps=10000000,
                words=[len(e['words']) for e in fw['engines']],
                loopback=bool(fw.get('extra_loopback',False)),
                divider=fw['engines'][1].get('divider',1),
                timeout=fw['engines'][1].get('timeout',0))
            (output/spec['id']).mkdir();save(output/spec['id']/'contract.json',spec);matrix.append(spec)
    save(output/'matrix.json',matrix)
    assert all(sha(ROOT/n)==sha(output/'source'/n) for n in names)
    image=json.loads(subprocess.check_output(docker()+['image','inspect',args.image],text=True))[0]
    assert image['Id']==args.image and image['Architecture']=='arm64'
    save(output/'runtime.json',dict(id=image['Id'],architecture=image['Architecture'],os=image['Os']))
    frozen={str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}
    save(output/'declaration.json',dict(schema='stalled-host-rtl-v1',phase=args.phase,
        baseline=BASELINE,tempo_revision=lock['revision'],runtime=args.image,
        source_revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        frozen_inputs=frozen,expected_runs=len(matrix),scope='RTL, free-running clock, generated I2C controller; no Linux/SDF/silicon'))
    return output


def inside(output):
    matrix=json.loads((output/'matrix.json').read_text())
    for arm in sorted({s['arm'] for s in matrix}):
        sources=RTL if arm=='flex-v3' else ['vendor/src/tt_um_protocol_emulator.v','vendor/src/tempo_core.v','vendor/src/tempo_fifo.v']
        cmd=['/opt/oss-cad-suite/bin/iverilog','-g2012','-s','stalled_host_tb','-o',str(output/arm/'sim.vvp')]
        if arm!='flex-v3':cmd+=['-DTEMPO']
        cmd += [str(ROOT/s) for s in sources]+[str(ROOT/HERE/'testbench.v')]
        p=subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        (output/arm/'compile.log').write_text(p.stdout)
        if p.returncode:raise RuntimeError('compile failed '+arm)
    def one(spec):
        folder=output/spec['id']
        cmd=['/opt/reviewer/icarus-bin/vvp',str(output/spec['arm']/'sim.vvp'),'+OUT='+str(folder),
            '+UART_WORDS='+str(spec['words'][0]),'+PULSE_WORDS='+str(spec['words'][1]),
            '+ALONE='+str(int(spec['isolated'])),'+LOOPBACK='+str(int(spec['loopback'])),
            '+DIVIDER='+str(spec['divider']),'+TIMEOUT='+str(spec['timeout']),
            '+PARTIAL='+str(int(bool(spec['partial_stage'])))]
        cmd += ['+R'+str(i)+'='+str(v) for i,v in enumerate(spec['responses_ps'])]
        with (folder/'simulation.log').open('w') as log:
            p=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,timeout=240)
        return dict(id=spec['id'],returncode=p.returncode,command=cmd)
    executions=[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in as_completed([pool.submit(one,s) for s in matrix]):
            executions.append(future.result());save(output/'executions.json',executions)
            print(str(len(executions))+'/'+str(len(matrix))+' '+executions[-1]['id']+' rc='+str(executions[-1]['returncode']),flush=True)
    return 0 if all(e['returncode']==0 for e in executions) else 1


def execute(output):
    declaration=json.loads((output/'declaration.json').read_text())
    assert all(sha(output/n)==d for n,d in declaration['frozen_inputs'].items())
    cmd=docker()+['run','--rm','--pull','never','--platform','linux/arm64','--network','none',
        '--read-only','--user',f'{os.getuid()}:{os.getgid()}',
        '--tmpfs','/tmp:rw,nosuid,nodev,size=128m,mode=1777',
        '--mount',f'type=bind,source={output/"source"},target=/work,readonly',
        '--mount',f'type=bind,source={output},target=/out','--workdir','/work',
        '--env','PYTHONDONTWRITEBYTECODE=1','--entrypoint','/usr/local/bin/python3',
        declaration['runtime'],'/work/'+HERE+'/run.py','inside','--output','/out']
    save(output/'command.json',cmd)
    with (output/'container.log').open('w') as log:
        p=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,timeout=3600)
    preserved=json.loads((output/'preservation-before.json').read_text())
    after={n:sha(ROOT/n) for n in preserved};save(output/'preservation-after.json',after)
    unchanged=all(sha(output/n)==d for n,d in declaration['frozen_inputs'].items())
    save(output/'finish.json',dict(returncode=p.returncode,frozen_inputs_unchanged=unchanged,
        baseline_and_prior_evidence_unchanged=preserved==after))
    assert unchanged and preserved==after
    return p.returncode


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('operation',choices=['run','inside']);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--tempo-root',type=Path);p.add_argument('--image',default=RUNTIME)
    p.add_argument('--phase',choices=['engineering','measured'],default='engineering')
    p.add_argument('--arms',nargs='+',choices=ARMS,default=ARMS)
    p.add_argument('--cases',nargs='+',choices=list(CASES),default=list(CASES))
    a=p.parse_args()
    if a.operation=='inside':return inside(a.output)
    if a.tempo_root is None:p.error('--tempo-root required')
    return execute(prepare(a))
if __name__=='__main__':raise SystemExit(main())
