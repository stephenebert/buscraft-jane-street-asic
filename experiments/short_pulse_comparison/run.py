#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Freeze and execute a public-port RTL comparison in an offline local container.

The input recording is open loop. No new Linux result is produced here.
All output directories must be new. Reuses the documented local runtime.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
HERE = 'experiments/short_pulse_comparison'
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
RUNTIME = 'sha256:001a5f02271f00a6b9dc994eac27a76957695e1c2fa6b195137a0df80e32a97e'
CASES = [('complete_fix-required-1500us',10,1500),
         ('complete_fix-required-1800us',10,1800),
         ('old-observe-late-1800us',1300,1800)]
RTL = ['src/flex_core.v','src/flex_loader.v','src/flex_top.v']

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2)+'\n')

def copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)

def docker():
    socket = Path.home()/'.docker/run/docker.sock'
    if not socket.exists():
        socket = Path('/var/run/docker.sock')
    return ['docker','--host','unix://'+str(socket)]

def external(row):
    # Only observed bus/IRQ inputs. Never replay the recorded event or UART.
    return (row['sda']<<6)|(row['scl']<<4)|(row['irq_n']<<7)|8

def extract(record):
    begin, end = record['arm_completed_ps'], record['end_ps']
    assert record['finished'] and record['failure'] is None
    rows = record['pin_rows']
    first = [r for r in rows if r['t_ps'] <= begin][-1]
    events = [[0, external(first)]]
    assert events[0][1] == 0xd8, 'source must start idle'
    for row in rows:
        if begin < row['t_ps'] <= end:
            value = external(row)
            if value != events[-1][1]:
                events.append([row['t_ps']-begin,value])
    return dict(begin_ps=begin,end_ps=end,duration_ps=end-begin,events=events,
                rule='post-arm public SDA/SCL/IRQ only; original event and UART outputs excluded')

def contract_for(spec, stimulus):
    from experiments.short_pulse_comparison.audit import digest
    inputs=[(0,1,1)]
    external_inputs=[(0,0xd8)]
    if not spec['isolated']:
        for when,value in stimulus['events']:
            state=((value>>6)&1,(value>>4)&1)
            if state != inputs[-1][1:]:
                inputs.append((100000000+when+1,*state))
            if value != external_inputs[-1][1]:
                external_inputs.append((100000000+when+1,value))
    end=100000000+stimulus['duration_ps']+2
    inputs.append((end,*inputs[-1][1:]))
    external_inputs.append((end,external_inputs[-1][1]))
    return dict(delay_ps=spec['delay_ps'],width_ps=spec['width_ps'],
        bit_period_ps=6400000,payload_hex=b'IRQ READY\r\n'.hex(),
        expect_target=not spec['isolated'],input_sha256=digest(inputs),
        external_sha256=digest(external_inputs))

def prepare(args):
    from experiments.short_pulse_linux.program import firmware, uart_firmware
    from experiments.short_pulse_comparison.tempo_program import firmware as tempo
    output = args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    old_map = {n:hashlib.sha256(subprocess.check_output(['git','show',BASELINE+':'+n],cwd=ROOT)).hexdigest() for n in RTL}
    preserve = set(old_map) | {str(p.relative_to(ROOT)) for p in (ROOT/'results').glob('short_pulse*') if p.is_file()}
    preserve |= {'experiments/short_pulse_linux/plan.json','experiments/short_pulse_linux/example_recipe.json',
        'results/spi_recovery_evidence.tar.gz','results/spi_recovery_routed_evidence.tar.gz'}
    baseline_zip='build/routing-final-package-01/protocol-emulator-flex-v3-39baefd6d366.zip'
    if (ROOT/baseline_zip).exists():
        preserve.add(baseline_zip)
        old_map[baseline_zip]='d7e6675fb0837b4dd650025b5cd2ba1ab12f6e312deb533230bb3ace84021d85'
    preserve_map = {n:sha(ROOT/n) for n in sorted(preserve)}
    assert all(preserve_map[n] == digest for n,digest in old_map.items())
    save(output/'preservation-before.json',preserve_map)
    names = RTL + ['tools/protocol_program.py','tools/hardware_profile.py','tools/uart_program.py',
        'experiments/short_pulse_linux/program.py','experiments/robust_trigger/program.py',
        'experiments/transaction_lifetime/program.py','experiments/robust_trigger/source-lock.json',
        'experiments/short_pulse_linux/example_recipe.json','docs/archive/plans/short-pulse-comparison-plan.md','LICENSE']
    names += [str(p.relative_to(ROOT)) for p in (ROOT/HERE).iterdir() if p.suffix in ('.py','.v')]
    for name in names:
        copy(ROOT/name, output/'source'/name)
    lock = json.loads((ROOT/'experiments/robust_trigger/source-lock.json').read_text())
    for name, identity in lock['files'].items():
        relative = name.removeprefix('protocol_emulator/')
        path = args.tempo_root/relative
        assert sha(path) == identity['sha256'], name
        copy(path, output/'source/vendor'/relative)
    # Compile firmware now; assert live generator bytes still match the snapshot.
    prior = json.loads((ROOT/'results/short_pulse_clean.json').read_text())
    qualified = {r['variant']+'-'+r['case_id']:r for r in prior['report']['cases']}
    copy(ROOT/'results/short_pulse_clean.json',output/'prior-clean-summary.json')
    matrix = []
    for identifier,delay,width in CASES:
        original = args.recordings/identifier/'wire/observations.json'
        if not original.is_file():
            original=args.recordings/(identifier+'.json')
        assert sha(original) == qualified[identifier]['evidence_sha256']['wire/observations.json'], 'recording is not the qualified clean result'
        record = json.loads(original.read_text())
        assert record['short_pulse']['delay_clocks'] == delay*20
        assert record['short_pulse']['pulse_width_clocks'] == width*20
        copy(original,output/'input-recordings'/f'{identifier}.json')
        stimulus = extract(record)
        (output/'inputs').mkdir(exist_ok=True)
        save(output/'inputs'/f'{identifier}.json',stimulus)
        lines, previous = [], 0
        for t,value in stimulus['events']:
            lines.append(f'{t-previous} {value:02x}\n');previous=t
        (output/'inputs'/f'{identifier}.dat').write_text(''.join(lines))
        ours = [uart_firmware(), firmware(delay*20,width*20).words]
        theirs = tempo(delay,width,args.tempo_root)
        for arm,programs,bits,capacity in [('flex-v3',ours,16,128),
                ('tempo',[e['words'] for e in theirs['engines']],24,64)]:
            folder = output/arm/identifier
            folder.mkdir(parents=True)
            for name,words in zip(('uart','pulse'),programs):
                (folder/(name+'.hex')).write_text(''.join(f'{w:06x}\n' for w in words))
            images = dict(engines=programs,word_bits=bits,words=[len(w) for w in programs],
                          free_words=[capacity-len(w) for w in programs],instruction_bits=sum(map(len,programs))*bits)
            if arm == 'tempo':
                images['native_manifest'] = theirs
            save(folder/'firmware.json',images)
            for isolated in (False,True):
                run_id=f'{arm}/{identifier}/'+('isolated' if isolated else 'busy')
                (output/run_id).mkdir()
                item=dict(id=run_id,arm=arm,case=identifier,isolated=isolated,
                    delay_ps=delay*1000000,width_ps=width*1000000,
                    duration_ps=stimulus['duration_ps'],words=images['words'])
                matrix.append(item)
                # Apply the SV recorder's fixed1ps settling convention to bus
                # transitions; no outputs from either candidate enter this hash.
                save(output/run_id/'contract.json',contract_for(item,stimulus))
    save(output/'matrix.json',matrix)
    assert all(sha(ROOT/n)==sha(output/'source'/n) for n in names), 'source changed during preparation'
    source_map = {str(p.relative_to(output/'source')):sha(p) for p in (output/'source').rglob('*') if p.is_file()}
    save(output/'source-manifest.json',source_map)
    image = json.loads(subprocess.check_output(docker()+['image','inspect',args.image],text=True))[0]
    assert image['Id'] == args.image and image['Architecture'] == 'arm64' and image['Os'] == 'linux'
    save(output/'image.json',image)
    frozen = {str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}
    declaration = dict(schema='short-pulse-comparison-declaration-v1',phase=args.phase,
        baseline=BASELINE,source_revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        runtime=args.image,frozen_inputs=frozen,plan_sha256=sha(ROOT/'docs/archive/plans/short-pulse-comparison-plan.md'),
        observation='sample public changes after1ps, same fixture for both arms',
        arm_epoch='final public loader arm request; no later host changes',
        stimulus_epoch_ps=100000000,scope='open-loop public input replay; no new Linux execution')
    save(output/'declaration.json',declaration)
    return output

def observations_from_csv(folder, spec):
    metadata=json.loads((folder/'observed.json').read_text())
    metadata.update(delay_ps=spec['delay_ps'],width_ps=spec['width_ps'],bit_period_ps=6400000,
                    payload_hex=b'IRQ READY\r\n'.hex(),expect_target=not spec['isolated'],
                    implementation=spec['arm'],case=spec['case'])
    rows=[]
    with (folder/'trace.csv').open() as source:
        for row in csv.DictReader(source):
            row={k:int(v,10 if k in ('t_ps','rst_n','ena') else 16) for k,v in row.items()}
            inputs=row['uio_in']
            row.update(sda=(inputs>>6)&1,scl=(inputs>>4)&1,event=(inputs>>1)&1,uart=(inputs>>3)&1)
            if rows and rows[-1]['t_ps']==row['t_ps']:
                rows[-1]=row
            else:
                rows.append(row)
    return dict(metadata=metadata,rows=rows)

def convert(folder, spec):
    save(folder/'observations.json',observations_from_csv(folder,spec))

def inside(output):
    matrix=json.loads((output/'matrix.json').read_text())
    executions=[]
    for arm in ('flex-v3','tempo'):
        sources=RTL if arm=='flex-v3' else ['vendor/src/tt_um_protocol_emulator.v','vendor/src/tempo_core.v','vendor/src/tempo_fifo.v']
        command=['/opt/oss-cad-suite/bin/iverilog','-g2012','-s','comparison_tb','-o',str(output/arm/'sim.vvp')]
        if arm=='tempo':command.append('-DTEMPO')
        command += [str(ROOT/s) for s in sources]+[str(ROOT/HERE/'testbench.v')]
        result=subprocess.run(command,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        (output/arm/'compile.log').write_text(result.stdout)
        if result.returncode:raise RuntimeError('compile failed: '+arm)
    for spec in matrix:
        folder=output/spec['id']
        command=['/opt/reviewer/icarus-bin/vvp',str(output/spec['arm']/'sim.vvp'),
            '+OUT='+str(folder),'+STIMULUS='+str(output/'inputs'/(spec['case']+'.dat')),
            '+UART_WORDS='+str(spec['words'][0]),'+PULSE_WORDS='+str(spec['words'][1]),
            '+ALONE='+str(int(spec['isolated'])),'+DURATION='+str(spec['duration_ps'])]
        with (folder/'simulation.log').open('w') as log:
            result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=180)
        executions.append(dict(id=spec['id'],command=command,returncode=result.returncode))
        save(output/'executions.json',executions)
        if result.returncode:raise RuntimeError('simulation failed: '+spec['id'])
        convert(folder,spec)

def execute(output):
    declaration=json.loads((output/'declaration.json').read_text())
    assert all(sha(output/n)==digest for n,digest in declaration['frozen_inputs'].items())
    command=docker()+['run','--rm','--pull','never','--platform','linux/arm64','--network','none',
        '--read-only','--user',f'{os.getuid()}:{os.getgid()}',
        '--tmpfs','/tmp:rw,nosuid,nodev,size=128m,mode=1777',
        '--mount',f'type=bind,source={output / "source"},target=/work,readonly',
        '--mount',f'type=bind,source={output},target=/out',
        '--workdir','/work','--env','PYTHONDONTWRITEBYTECODE=1','--entrypoint','/usr/local/bin/python3',
        declaration['runtime'],'/work/'+HERE+'/run.py','inside','--output','/out']
    save(output/'command.json',command)
    with (output/'container.log').open('w') as log:
        result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=2200)
    before=json.loads((output/'preservation-before.json').read_text())
    after={n:sha(ROOT/n) for n in before}
    save(output/'preservation-after.json',after)
    unchanged=all(sha(output/n)==digest for n,digest in declaration['frozen_inputs'].items())
    save(output/'finish.json',dict(returncode=result.returncode,frozen_inputs_unchanged=unchanged,
        baseline_and_prior_evidence_unchanged=before==after))
    assert unchanged and before==after
    return result.returncode

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['run','inside'])
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--recordings',type=Path)
    parser.add_argument('--tempo-root',type=Path)
    parser.add_argument('--image',default=RUNTIME)
    parser.add_argument('--phase',choices=['engineering','measured'],default='engineering')
    args=parser.parse_args()
    if args.operation=='inside':
        inside(args.output);return 0
    if args.recordings is None or args.tempo_root is None:parser.error('recordings and Tempo source required')
    return execute(prepare(args))

if __name__=='__main__':
    raise SystemExit(main())
