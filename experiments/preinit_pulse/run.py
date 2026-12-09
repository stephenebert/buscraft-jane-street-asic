#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Freeze, run and independently audit pre-initialization wire qualification."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.short_pulse_comparison import run as old
from experiments.short_pulse_comparison.audit import audit, decode_i2c
from experiments.short_pulse_comparison.test_audit import controls as rejection_controls
from experiments.preinit_pulse.inputs import make, PREFIXES, RECORD_ID, RECORD_SHA
sha, save, copy = old.sha, old.save, old.copy
HERE = 'experiments/preinit_pulse'


def contract_for(spec, stimulus):
    result = old.contract_for(spec, stimulus)
    result['expect_target'] = spec['target_present'] and not spec['isolated']
    return result


def observations_from_csv(folder, spec):
    result = old.observations_from_csv(folder, spec)
    result['metadata']['expect_target'] = spec['target_present'] and not spec['isolated']
    return result


def prepare(args):
    from experiments.short_pulse_linux.program import firmware, uart_firmware
    from experiments.preinit_pulse.tempo_program import firmware as recovery
    from experiments.short_pulse_comparison.tempo_program import firmware as legacy
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    assert args.phase == 'engineering' or (not args.engineering_prefix and args.candidate == 'recovery')
    before = json.loads((ROOT/'results/short_pulse_comparison.json').read_text())['preserved_files']
    before = dict(before)
    for path in (ROOT/'experiments/short_pulse_comparison').iterdir():
        if path.is_file(): before[str(path.relative_to(ROOT))] = sha(path)
    for path in (ROOT/'results').glob('short_pulse*'):
        if path.is_file(): before[str(path.relative_to(ROOT))] = sha(path)
    assert all(sha(ROOT/n) == v for n, v in before.items()), 'baseline changed before preparation'
    save(output/'preservation-before.json', before)
    names = old.RTL + ['tools/protocol_program.py', 'tools/hardware_profile.py', 'tools/uart_program.py',
        'experiments/short_pulse_linux/program.py', 'experiments/robust_trigger/program.py',
        'experiments/robust_trigger/stimulus.py', 'experiments/robust_trigger/plan.json',
        'experiments/transaction_lifetime/program.py', 'experiments/robust_trigger/source-lock.json',
        'docs/archive/plans/preinit-pulse-plan.md', 'LICENSE']
    for relative in (HERE, old.HERE):
        names += [str(p.relative_to(ROOT)) for p in (ROOT/relative).iterdir() if p.suffix in ('.py','.v')]
    for name in names: copy(ROOT/name, output/'source'/name)
    lock = json.loads((ROOT/'experiments/robust_trigger/source-lock.json').read_text())
    for name, identity in lock['files'].items():
        relative = name.removeprefix('protocol_emulator/')
        assert sha(args.tempo_root/relative) == identity['sha256'], name
        copy(args.tempo_root/relative, output/'source/vendor'/relative)
    assert sha(args.recording) == RECORD_SHA, 'input is not qualified Linux recording'
    copy(args.recording, output/'input-recordings'/f'{RECORD_ID}.json')
    record = json.loads(args.recording.read_text())
    tempo = (recovery if args.candidate == 'recovery' else legacy)(10, 1800, args.tempo_root)
    programs = [('flex-v3', [uart_firmware(), firmware(200,36000).words], 16,128),
                ('tempo', [e['words'] for e in tempo['engines']],24,64)]
    prefixes = args.engineering_prefix or PREFIXES
    matrix = []
    for prefix in prefixes:
        for present in (False, True):
            identifier = prefix+'-target'+str(int(present))
            stimulus = make(record, prefix, present)
            (output/'inputs').mkdir(exist_ok=True)
            save(output/'inputs'/f'{identifier}.json', stimulus)
            previous, lines = 0, []
            for t, value in stimulus['events']:
                lines.append(f'{t-previous} {value:02x}\n'); previous=t
            (output/'inputs'/f'{identifier}.dat').write_text(''.join(lines))
            for arm, engines, bits, capacity in programs:
                folder = output/arm/identifier
                folder.mkdir(parents=True)
                for name, words in zip(('uart','pulse'),engines):
                    (folder/(name+'.hex')).write_text(''.join(f'{w:06x}\n' for w in words))
                images = dict(engines=engines, words=[len(w) for w in engines],word_bits=bits,
                              free_words=[capacity-len(w) for w in engines])
                if arm == 'tempo': images['native_manifest'] = tempo
                save(folder/'firmware.json',images)
                for isolated in (False,True):
                    run_id=f'{arm}/{identifier}/'+('isolated' if isolated else 'busy')
                    (output/run_id).mkdir()
                    spec=dict(id=run_id,arm=arm,case=identifier, prefix=prefix,
                        target_present=present,isolated=isolated,delay_ps=10_000_000,
                        width_ps=1_800_000_000,duration_ps=stimulus['duration_ps'],words=images['words'])
                    assert spec['duration_ps']+100_000_000 < 52_416_000_000
                    matrix.append(spec)
                    save(output/run_id/'contract.json',contract_for(spec,stimulus))
    save(output/'matrix.json',matrix)
    assert all(sha(ROOT/n)==sha(output/'source'/n) for n in names), 'source changed during preparation'
    save(output/'source-manifest.json',{str(p.relative_to(output/'source')):sha(p)
         for p in (output/'source').rglob('*') if p.is_file()})
    image=json.loads(subprocess.check_output(old.docker()+['image','inspect',args.image],text=True))[0]
    assert image['Id']==args.image and image['Architecture']=='arm64' and image['Os']=='linux'
    save(output/'image.json',image)
    frozen={str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}
    save(output/'declaration.json',dict(schema='preinit-pulse-declaration-v1',phase=args.phase,
        baseline=old.BASELINE,source_revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        runtime=args.image,candidate=args.candidate,expected_runs=len(matrix),prefixes=list(prefixes),
        frozen_inputs=frozen,plan_sha256=sha(ROOT/'docs/archive/plans/preinit-pulse-plan.md'),
        observation='public changes after 1ps; one fixture for both arms',
        arm_epoch='final public loader arm request; no later host changes',stimulus_epoch_ps=100_000_000,
        scope='startup input replay plus generated prefixes; fresh Linux is a separate stage'))
    return output


def inside(output):
    matrix=json.loads((output/'matrix.json').read_text())
    for arm in ('flex-v3','tempo'):
        sources=old.RTL if arm=='flex-v3' else ['vendor/src/tt_um_protocol_emulator.v','vendor/src/tempo_core.v','vendor/src/tempo_fifo.v']
        command=['/opt/oss-cad-suite/bin/iverilog','-g2012','-s','comparison_tb','-o',str(output/arm/'sim.vvp')]
        if arm=='tempo': command.append('-DTEMPO')
        command += [str(ROOT/s) for s in sources]+[str(ROOT/old.HERE/'testbench.v')]
        result=subprocess.run(command,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        (output/arm/'compile.log').write_text(result.stdout)
        if result.returncode: raise RuntimeError('compile failed: '+arm)
    def one(spec):
        folder=output/spec['id']
        command=['/opt/reviewer/icarus-bin/vvp',str(output/spec['arm']/'sim.vvp'),
            '+OUT='+str(folder),'+STIMULUS='+str(output/'inputs'/(spec['case']+'.dat')),
            '+UART_WORDS='+str(spec['words'][0]),'+PULSE_WORDS='+str(spec['words'][1]),
            '+ALONE='+str(int(spec['isolated'])),'+DURATION='+str(spec['duration_ps'])]
        with (folder/'simulation.log').open('w') as log:
            result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=180)
        if result.returncode == 0: save(folder/'observations.json',observations_from_csv(folder,spec))
        return dict(id=spec['id'],command=command,returncode=result.returncode)
    executions=[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(one,spec) for spec in matrix]
        for future in as_completed(futures):
            executions.append(future.result())
            save(output/'executions.json',executions)
            print(f'{len(executions)}/{len(matrix)} '+executions[-1]['id'],flush=True)
    assert all(r['returncode']==0 for r in executions), 'simulation execution failed'


def execute(output):
    declaration=json.loads((output/'declaration.json').read_text())
    assert all(sha(output/n)==v for n,v in declaration['frozen_inputs'].items())
    command=old.docker()+['run','--rm','--pull','never','--platform','linux/arm64','--network','none',
        '--read-only','--user',f'{os.getuid()}:{os.getgid()}',
        '--tmpfs','/tmp:rw,nosuid,nodev,size=128m,mode=1777',
        '--mount',f'type=bind,source={output / "source"},target=/work,readonly',
        '--mount',f'type=bind,source={output},target=/out',
        '--workdir','/work','--env','PYTHONDONTWRITEBYTECODE=1','--entrypoint','/usr/local/bin/python3',
        declaration['runtime'],'/work/'+HERE+'/run.py','inside','--output','/out']
    save(output/'command.json',command)
    with (output/'container.log').open('w') as log:
        result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=3600)
    before=json.loads((output/'preservation-before.json').read_text())
    after={n:sha(ROOT/n) for n in before}
    save(output/'preservation-after.json',after)
    unchanged=all(sha(output/n)==v for n,v in declaration['frozen_inputs'].items())
    save(output/'finish.json',dict(returncode=result.returncode,frozen_inputs_unchanged=unchanged,
                                 baseline_and_prior_evidence_unchanged=before==after))
    assert unchanged and before==after
    return result.returncode


def examine(folder, controls=False):
    declaration=json.loads((folder/'declaration.json').read_text())
    assert all(sha(folder/n)==v for n,v in declaration['frozen_inputs'].items()),'frozen input changed'
    assert json.loads((folder/'finish.json').read_text())==dict(returncode=0,
        frozen_inputs_unchanged=True,baseline_and_prior_evidence_unchanged=True)
    matrix=json.loads((folder/'matrix.json').read_text())
    assert len(matrix)==declaration['expected_runs']==len(declaration['prefixes'])*8
    assert len({s['id'] for s in matrix})==len(matrix)
    executed=json.loads((folder/'executions.json').read_text())
    assert sorted(r['id'] for r in executed)==sorted(s['id'] for s in matrix)
    assert all(r['returncode']==0 for r in executed)
    record=json.loads((folder/'input-recordings'/f'{RECORD_ID}.json').read_text())
    rows=[]
    for spec in matrix:
        stimulus=make(record,spec['prefix'],spec['target_present'])
        assert stimulus==json.loads((folder/'inputs'/(spec['case']+'.json')).read_text())
        path=folder/spec['id']
        normalized=observations_from_csv(path,spec)
        assert normalized==json.loads((path/'observations.json').read_text())
        assert contract_for(spec,stimulus)==json.loads((path/'contract.json').read_text())
        if spec['isolated']: continue
        item=dict(id=spec['id'],target_present=spec['target_present'],prefix=spec['prefix'],arm=spec['arm'])
        isolated=path.parent/'isolated'
        for label,case in [('busy',path),('isolated',isolated)]:
            try:
                item[label]=audit(case/'observations.json',isolated/'observations.json',case/'contract.json')
                if label=='busy':
                    frames=decode_i2c(normalized['rows'])
                    expected=stimulus['segments'][0]['decoded_frames']
                    assert len(frames)>=11
                    for actual, predicted in zip(frames[:11],expected):
                        assert actual['bytes']==predicted['bytes'] and actual['acks']==predicted['acks']
                        assert actual['start_ps']==predicted['start_ps']+100_000_001
                        assert actual['end_ps']==predicted['end_ps']+100_000_001
                    item['configuration_writes_verified']=11
            except Exception as error: item[label]=dict(status='failed',error=str(error))
        if controls and all(item[k]['status']=='passed' for k in ('busy','isolated')):
            item['controls']=rejection_controls(path/'observations.json',isolated/'observations.json',path/'contract.json')
            assert item['controls']['passed']
        rows.append(item)
    passed=all(r[k]['status']=='passed' for r in rows for k in ('busy','isolated'))
    return dict(schema='preinit-pulse-wire-audit-v1',status='qualified_tie' if passed else 'inconclusive',
        phase=declaration['phase'],candidate=declaration['candidate'],cases=rows,
        conclusion='Both arms meet the declared startup/background pulse and UART contract.' if passed else
        'Retained failures require inspection; a failed port does not establish hardware incapability.',
        scope='Open-loop digital RTL replay; separate fresh Linux confirmation; no SDF or silicon measurement.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['run','inside','audit'])
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--recording',type=Path)
    parser.add_argument('--tempo-root',type=Path)
    parser.add_argument('--image',default=old.RUNTIME)
    parser.add_argument('--phase',choices=['engineering','measured'],default='engineering')
    parser.add_argument('--candidate',choices=['legacy','recovery'],default='recovery')
    parser.add_argument('--engineering-prefix',action='append',choices=PREFIXES)
    parser.add_argument('--reaudit',action='store_true')
    args=parser.parse_args()
    if args.operation=='inside': inside(args.output); return 0
    if args.operation=='audit':
        result=examine(args.output,controls=True)
        if args.reaudit: print(json.dumps(result)); return 0
        assert not (args.output/'audit.json').exists(), 'refusing to replace audit'
        save(args.output/'audit.json',result)
        print(result['status']); return 0 if result['status']=='qualified_tie' else 1
    if args.recording is None or args.tempo_root is None: parser.error('recording and Tempo source required')
    return execute(prepare(args))


if __name__=='__main__': raise SystemExit(main())
