#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the additive checksum/recovery study from captured source inputs."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.checksum_recovery import schedule as stimulus
from experiments.checksum_recovery.program import ALGORITHMS, checksum_recovery_program
from experiments.hardware_extension.firmware import uart_peer

BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
CORE = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
RETAINED_CORE = 'experiments/flexibility/rtl/flex_core.v'
CANDIDATE_CORE = 'experiments/hardware_extension/rtl/flex_core.v'
FROZEN = {
    'src/flex_core.v':'8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
    'src/flex_loader.v':'0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
    'src/flex_top.v':'6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
    'src/programmable_output.v':'c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a',
    'src/project.v':'d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c'}


def require(condition, message):
    if not condition: raise ValueError(message)


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for part in iter(lambda:stream.read(1048576),b''): h.update(part)
    return h.hexdigest()


def save(path, data): Path(path).write_text(json.dumps(data,indent=2)+'\n')
def read(path): return json.loads(Path(path).read_text())


def hardware_binding(sources):
    """Allow only the exact adopted core while keeping frozen identities explicit."""
    require(set(FROZEN) | {RETAINED_CORE, CANDIDATE_CORE} <= set(sources),
            'hardware source inventory incomplete')
    production = {name: sources[name] for name in FROZEN}
    for name, digest in FROZEN.items():
        allowed = {digest, CORE} if name == 'src/flex_core.v' else {digest}
        require(production[name] in allowed, 'unqualified production RTL: ' + name)
    require(sources[RETAINED_CORE] == FROZEN['src/flex_core.v'], 'retained frozen core changed')
    require(sources[CANDIDATE_CORE] == CORE, 'candidate RTL changed')
    return dict(frozen_baseline=BASELINE, frozen_rtl_hashes=dict(FROZEN),
                production_rtl_hashes=production, compiled_core_sha256=CORE,
                retained_core=dict(path=RETAINED_CORE, sha256=sources[RETAINED_CORE]))


def invoke(command, folder, name, timeout=600):
    command=list(map(str,command))
    with (folder/(name+'.log')).open('x') as log:
        result=subprocess.run(command,cwd=folder,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
    record=dict(command=command,returncode=result.returncode,log_sha256=sha(folder/(name+'.log')))
    save(folder/(name+'.json'),record)
    require(result.returncode==0,'command failed: '+str(folder/(name+'.log')))
    return record


def configurations(quick=False):
    cases=[]
    for algorithm in ALGORITHMS:
        for hz in ((40_000_000,) if quick else (20_000_000,40_000_000)):
            for engine in ((0,) if quick else (0,1)):
                for phase in ((1,) if hz==20_000_000 or quick else (1,13)):
                    cases.append(dict(name='%s-%d-e%d-p%d'%(algorithm,hz,engine,phase),algorithm=algorithm,
                        clock_hz=hz,engine=engine,phase_ns=phase,length=4,
                        suite='quick' if quick else 'full',watchdog_units=64*(hz//20_000_000),
                        mutation=None,expected_success=True))
    if not quick:
        for algorithm in ALGORITHMS:
            for length in (1,9,16,255):
                cases.append(dict(name='%s-length-%d'%(algorithm,length),algorithm=algorithm,
                    clock_hz=40_000_000,engine=0,phase_ns=13,length=length,
                    suite='values' if length==1 else 'boundary',watchdog_units=128 if length==1 else 2048,
                    mutation=None,expected_success=True))
    for algorithm,mutation,suite in (
        ('sum8','no-cs','abort-control'),('sum8','no-acc-reset','reset-control'),
        ('crc8_smbus','zero-crc-feedback','crc-control'),('crc8_maxim','zero-crc-feedback','crc-control')):
        cases.append(dict(name='%s-%s'%(algorithm,mutation),algorithm=algorithm,
            clock_hz=40_000_000,engine=0,phase_ns=13,length=4,suite=suite,
            watchdog_units=128,mutation=mutation,expected_success=False))
    return cases


def mutated(words, kind):
    if kind is None: return list(words)
    if kind=='no-cs':
        result=[0x2000 if w>>12==12 and (w>>6)&3==3 and (w>>8)&1 else w for w in words]
    elif kind=='no-acc-reset': result=[0x2000 if w==0x4400 else w for w in words]
    elif kind=='zero-crc-feedback': result=[w&0xFF00 if w>>8 in (0x47,0x48) else w for w in words]
    else: raise ValueError('unknown mutation')
    require(result!=list(words),'mutation did not alter firmware')
    return result


def successful(result): return result.get('passed') is True or result.get('status')=='passed'


def expect_application(result, case):
    if case['expected_success']:
        require(successful(result),'application failed: '+case['name'])
        return dict(expected='passed',met=True)
    failures=set(result.get('failure_counts',{}))
    wanted={'deselection_release_bound'} if case['mutation']=='no-cs' else {'reply_bit','reply_byte'}
    allowed={'deselection_release_bound','deselected_reenabled','reply_bit','reply_byte',
             'reply_setup_hold','public_execution_status','idle_miso_driven','final_execution_status'}
    require(not successful(result) and bool(failures&wanted) and failures<=allowed,
            'negative control did not fail for its intended behavior: '+case['name']+' '+str(sorted(failures)))
    return dict(expected='behavioral rejection',required_failure_any=sorted(wanted),
                observed_failures=sorted(failures),met=True)


def execute(args):
    from experiments.checksum_recovery import audit
    output=args.output.resolve()
    planned=read(output/'planned.json')
    require(planned==configurations(args.quick),'expanded run plan differs')
    binding = hardware_binding(read(output/'source-manifest.json'))
    require(read(output/'declaration.json')['hardware_binding'] == binding,
            'declared hardware identities differ')
    report=dict(schema='buscraft-checksum-recovery-execution-v1',status='running',
        engineering_subset=args.quick,baseline_commit=BASELINE,candidate_core_sha256=CORE,
        hardware_binding=binding,
        plan_sha256=sha(output/'plan.json'),planned_sha256=sha(output/'planned.json'),runs=[],
        limits=['Functional candidate RTL with public-port observations; no SDF, board or silicon measurements.',
                'Fixed-length computed checksum reply, not checksum validation or general SPI packet parsing.',
                'Matched external timing contracts at selected phases; not an exhaustive phase or maximum-speed proof.',
                'Normal deselection recovers autonomously; watchdog faults need selected-engine public STOP/START.'])
    try:
        compiled={}
        for hz in sorted({case['clock_hz'] for case in planned}):
            folder=output/('compiled-'+str(hz));folder.mkdir()
            invoke([args.iverilog,'-g2012','-s','checksum_recovery_tb',
                '-Pchecksum_recovery_tb.CLOCK_PERIOD_PS=%d'%(10**12//hz),'-o',folder/'test.vvp',
                ROOT/'src/flex_top.v',ROOT/'src/flex_loader.v',
                ROOT/'experiments/hardware_extension/rtl/flex_core.v',
                ROOT/'experiments/checksum_recovery/testbench.v'],folder,'compile')
            compiled[hz]=folder/'test.vvp'
        for case in planned:
            folder=output/case['name'];folder.mkdir()
            program=checksum_recovery_program(case['length'],case['algorithm'],case['clock_hz'],case['watchdog_units'])
            words=mutated(program.words,case['mutation'])
            uart=uart_peer(128*(case['clock_hz']//20_000_000))
            require(len(words)<=128 and len(uart)<=128,'firmware exceeds instruction memory')
            for name,image in (('target',words),('uart',uart)):
                (folder/(name+'.hex')).write_text(''.join('%04x\n'%w for w in image))
            save(folder/'program.json',dict(words=words,labels=program.labels,instruction_set=program.instruction_set,
                mutation=case['mutation'],word_count=len(words),uart_words=len(uart),
                target_sha256=sha(folder/'target.hex'),uart_sha256=sha(folder/'uart.hex')))
            row=dict(configuration=case,program_sha256=sha(folder/'program.json'),captures=[])
            pair=[]
            for alone in (False,True):
                dest=folder/('isolated' if alone else 'busy');dest.mkdir()
                ns=case['watchdog_units']*256*10**9//case['clock_hz']
                schedule=stimulus.schedule(case['engine'],case['length'],case['algorithm'],ns,case['suite']).write(dest,case['suite'])
                schedule_hash=sha(dest/'schedule.json');stimulus_hash=sha(dest/'stimulus.dat')
                command=[args.vvp,compiled[case['clock_hz']],f'+OUT={dest}',f'+PROGRAM={folder/"target.hex"}',
                    f'+UART={folder/"uart.hex"}',f'+STIMULUS={dest/"stimulus.dat"}',
                    f'+ENGINE={case["engine"]}',f'+SPI_WORDS={len(words)}',f'+UART_WORDS={len(uart)}',
                    f'+ALONE={int(alone)}',f'+PHASE={case["phase_ns"]}']
                save(dest/'launch.json',dict(command=list(map(str,command)),configuration=case,
                    target_sha256=sha(folder/'target.hex'),uart_sha256=sha(folder/'uart.hex'),
                    schedule_sha256=schedule_hash,stimulus_sha256=stimulus_hash,
                    vvp_sha256=sha(compiled[case['clock_hz']]),alone=alone))
                invoke(command,dest,'simulation')
                require(sha(dest/'schedule.json')==schedule_hash and sha(dest/'stimulus.dat')==stimulus_hash,
                        'schedule changed during simulation')
                meta=read(dest/'observed.json')
                meta.update(clock_hz=case['clock_hz'],spi_engine=case['engine'],
                    spi_mapping=stimulus.MAPS[case['engine']],uart_pin=stimulus.UART_PINS[case['engine']],
                    phase_ns=case['phase_ns'],alone=alone,algorithm=case['algorithm'],length=case['length'],
                    watchdog_units=case['watchdog_units'],schedule_sha256=schedule_hash,
                    stimulus_sha256=stimulus_hash,suite=case['suite'],duration_ns=schedule['duration_ns'],
                    plan_sha256=sha(output/'plan.json'),spi_words=len(words),uart_words=len(uart))
                save(dest/'meta.json',meta)
                result=None if alone else audit.audit_run(dest)
                if result is not None:
                    save(dest/'audit.json',result)
                    row['expectation']=expect_application(result,case)
                row['captures'].append(dict(alone=alone,folder=str(dest.relative_to(output)),audit=result))
                pair.append(dest)
            comparison=audit.compare_uart(pair)
            save(folder/'uart-comparison.json',comparison)
            require(successful(comparison),'peer UART comparison failed: '+case['name'])
            row['uart_comparison']=comparison;report['runs'].append(row)
            save(output/'report.json',report)
            print(json.dumps(dict(completed=len(report['runs']),planned=len(planned),name=case['name'],
                                  cases=len(schedule['cases']))),flush=True)
        require([r['configuration'] for r in report['runs']]==planned,'completed run inventory differs')
        report['status']='passed'
    except Exception as error:
        report.update(status='failed',error=repr(error));raise
    finally:
        save(output/'report.json',report)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--iverilog',required=True)
    parser.add_argument('--vvp',required=True)
    parser.add_argument('--quick',action='store_true',help='Engineering subset, not the full result')
    parser.add_argument('--frozen',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    args.iverilog=str(Path(args.iverilog).resolve());args.vvp=str(Path(args.vvp).resolve())
    if args.frozen: execute(args);return
    output=args.output.resolve();require(not output.exists(),'use a fresh output directory');output.mkdir(parents=True)
    paths=set(FROZEN)|{RETAINED_CORE,CANDIDATE_CORE,
        'experiments/hardware_extension/firmware.py','tools/protocol_program.py','tools/hardware_profile.py',
        'experiments/clock40_protocol_paths/observe.py'}
    paths.update(str(p.relative_to(ROOT)) for p in (ROOT/'experiments/checksum_recovery').iterdir()
                 if p.is_file() and p.suffix in ('.py','.v','.json','.md'))
    sources={name:sha(ROOT/name) for name in sorted(paths)}
    binding = hardware_binding(sources)
    for name,digest in sources.items():
        dest=output/'source'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,dest);require(sha(dest)==digest,'source changed during copy')
    save(output/'source-manifest.json',sources)
    shutil.copyfile(ROOT/'experiments/checksum_recovery/plan.json',output/'plan.json')
    save(output/'planned.json',configurations(args.quick))
    tool_paths=[Path(args.iverilog),Path(args.vvp),Path(sys.executable).resolve()]
    for path in tuple(tool_paths):
        native=path.parent.parent/'libexec'/path.name
        if native.is_file():tool_paths.append(native)
    declaration=dict(schema='buscraft-checksum-recovery-freeze-v1',
        frozen_at=datetime.now(timezone.utc).isoformat(),
        working_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        hardware_binding=binding,
        plan_sha256=sha(output/'plan.json'),planned_sha256=sha(output/'planned.json'),
        source_manifest_sha256=sha(output/'source-manifest.json'),
        tool_sha256={str(path):sha(path) for path in tool_paths},
        source_execution='Fresh isolated Python process importing the copied source tree.')
    save(output/'declaration.json',declaration)
    invoke([args.iverilog,'-V'],output,'iverilog-version')
    invoke([args.vvp,'-V'],output,'vvp-version')
    command=[sys.executable,'-I','-B',output/'source/experiments/checksum_recovery/run.py',
        '--frozen','--output',output,'--iverilog',args.iverilog,'--vvp',args.vvp]
    if args.quick:command.append('--quick')
    invoke(command,output,'execution',timeout=3600)
    for name,digest in sources.items():
        require(sha(ROOT/name)==digest and sha(output/'source'/name)==digest,'source changed during execution: '+name)
    save(output/'source-check.json',dict(status='passed',files=len(sources),source_manifest_sha256=sha(output/'source-manifest.json')))
    print(json.dumps(dict(status='passed',output=str(output))),flush=True)


if __name__=='__main__':main()
