#!/usr/bin/env python3
"""Public identity and bounded 40MHz reply checks on explicitly bound functional gates."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.identity_regression.run import RTL, sha, save, need
from experiments.identity_readback.run import decode_uart
from experiments.max31855.audit import compare_uart
from experiments.max31855.run import MAPS, UART_PINS
from experiments.reply_sequence.audit import audit
from experiments.reply_sequence.run import schedule
from experiments.reply_sequence.program import HEALTHY_FAULT_RECOVERY
from tools.reproduction_inputs import executable
MODELS={
 'sg13cmos5l_stdcell.v':'b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2',
 'sg13cmos5l_udp.v':'5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055'}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--netlist',type=Path,required=True)
    p.add_argument('--netlist-sha256',required=True)
    p.add_argument('--physical',type=Path,required=True)
    p.add_argument('--reply-evidence',type=Path,default=ROOT/'experiments/reply_sequence/evidence/clock40-full-01')
    p.add_argument('--pdk',type=Path,default=Path(os.environ['PDK_ROOT']) if os.environ.get('PDK_ROOT') else None)
    p.add_argument('--iverilog',default='iverilog');p.add_argument('--vvp',default='vvp')
    args=p.parse_args();out=args.output.resolve();physical=args.physical.resolve();netlist=args.netlist.resolve()
    need(not out.exists(),'choose a new output directory')
    need(args.pdk is not None,'pass --pdk or set PDK_ROOT')
    compiler_path,simulator=executable(args.iverilog),executable(args.vvp)
    out.mkdir(parents=True);source=out/'source'
    report=dict(schema='identity-gate-controls-v1',status='running',commands=[],
        scope='Functional final-netlist simulation, no SDF. Full identity control bench plus representative 8-read sequence on engine0 only; not the full89-simulation matrix.')
    hashes={}
    def copy(path,name):
        dest=source/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,dest);hashes[name]=sha(dest)
        return dest
    def invoke(command,label,negative=False):
        command=list(map(str,command));entry=dict(label=label,command=command);report['commands'].append(entry)
        save(out/'result.json',report)
        result=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=900)
        log=out/(label+'.log');log.write_text(result.stdout);entry.update(exit_code=result.returncode,log_sha256=sha(log))
        need(bool(result.returncode)==negative,'unexpected command status: '+label)
        return result.stdout
    try:
        need(netlist==physical/'runs/candidate/final/nl/tt_um_stephen_ebert_flex.nl.v','expected final exported netlist')
        need(sha(netlist)==args.netlist_sha256,'netlist hash differs')
        prep=json.loads((physical/'preparation.json').read_text())
        need(prep['candidate_rtl_sha256']==RTL and prep['fresh_synthesis'] and not prep['initial_state_imported'],'physical origin differs')
        for name,digest in RTL.items():
            need(sha(ROOT/name)==digest and sha(physical/'input'/Path(name).name)==digest,'candidate source differs')
            copy(ROOT/name,name)
        gate=copy(netlist,'gates/candidate.v');copy(physical/'preparation.json','gates/preparation.json')
        model_paths=[]
        for name,digest in MODELS.items():
            path=args.pdk/'ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog'/name
            need(sha(path)==digest,'cell model differs');model_paths.append(copy(path,'models/'+name))
        relatives=['experiments/identity_readback/testbench.v','experiments/identity_readback/run.py',
          'experiments/identity_regression/run.py','experiments/identity_regression/replay_controls.py',
          'experiments/identity_regression/PLAN.md','experiments/reply_sequence/testbench.v',
          'experiments/reply_sequence/program.py','experiments/reply_sequence/run.py',
          'experiments/reply_sequence/audit.py','experiments/reply_sequence/timing_profiles.json',
          'experiments/max31855/audit.py','experiments/max31855/run.py',
          'tools/protocol_program.py','tools/hardware_profile.py','tools/uart_program.py','tools/reply_sequence.py','tools/reproduction_inputs.py']
        for name in relatives: copy(ROOT/name,name)
        report.update(source_hashes=hashes,netlist_sha256=args.netlist_sha256,physical=str(physical),
                      tools={str(path):sha(path) for path in (compiler_path,simulator)})
        compiler=[compiler_path,'-g2012','-DFUNCTIONAL','-DSIM']
        invoke(compiler+['-s','identity_readback_tb','-o',out/'identity.vvp',*model_paths,gate,
                        source/'experiments/identity_readback/testbench.v'],'identity-compile')
        positive=out/'identity-positive';positive.mkdir()
        log=invoke([simulator,out/'identity.vvp','+OUT_DIR='+str(positive)],'identity-positive')
        match=re.search(r'^RESULT cases=(\d+) checks=(\d+) addresses=(\d+) peer_cycles=(\d+)$',log,re.M)
        need(match is not None,'identity inventory missing')
        counts=dict(zip(('cases','checks','addresses','peer_cycles'),map(int,match.groups())))
        need(counts==dict(cases=14,checks=88735,addresses=1284,peer_cycles=24895),'identity inventory differs from unchangedRTL result')
        values=decode_uart((positive/'uart-bits.txt').read_text().strip())
        report['identity']=dict(**counts,uart_frames=len(values),uart_payloads=sorted(set(values)))
        negative=out/'identity-corrupt';negative.mkdir()
        log=invoke([simulator,out/'identity.vvp','+OUT_DIR='+str(negative),'+CORRUPT_LOAD'],'identity-corrupt',True)
        need('PROGRAM_MISMATCH engine=1 address=73' in log,'negative identity control failed for wrong reason')
        report['identity_corruption_detected']=True
        retained=args.reply_evidence.resolve();prior=json.loads((retained/'result.json').read_text())
        need(prior['status']=='passed' and prior['timing']['clock_period_ns']==25,'40MHz source evidence unavailable')
        timing=prior['timing'];save(out/'timing.json',timing)
        for name in ('cycle','hold_last'):
            need(sha(retained/(name+'.hex'))==prior['image_binding'][name]['sha256'],'reply image differs')
            copy(retained/(name+'.hex'),'images/'+name+'.hex')
        need(sha(retained/'uart.hex')==prior['uart_binding']['sha256'],'UART image differs')
        copy(retained/'uart.hex','images/uart.hex');shutil.copyfile(retained/'uart.hex',out/'uart.hex')
        report['reply_evidence']=dict(path=str(retained),result_sha256=sha(retained/'result.json'),timing=timing)
        invoke(compiler+['-s','max31855_tb','-Pmax31855_tb.CLOCK_PERIOD_NS=25','-o',out/'reply.vvp',
                        *model_paths,gate,source/'experiments/reply_sequence/testbench.v'],'reply-compile')
        report['reply_runs']=[]
        for policy in ('cycle','hold_last'):
            pair=[]
            for alone in (True,False):
                run=out/(policy+('-isolated' if alone else '-busy'));run.mkdir();pair.append(run)
                stimulus=schedule(0,'exhaustion',timing);stimulus.save(run)
                invoke([simulator,out/'reply.vvp','+OUT='+str(run),
                    '+PROGRAM='+str(source/'images'/(policy+'.hex')),'+STIMULUS='+str(run/'stimulus.dat'),
                    '+ENGINE=0','+SENSOR_WORDS='+str(prior['program_words'][policy]),'+UART_WORDS=20',
                    '+ALONE='+str(int(alone)),'+PHASE=1','+RESTART=0'],run.name)
                meta=json.loads((run/'observed.json').read_text())
                meta.update(timing=timing,mapping=MAPS[0],uart_pin=UART_PINS[0],frames=list(HEALTHY_FAULT_RECOVERY),policy=policy)
                save(run/'meta.json',meta)
                if not alone:
                    result=audit(run);save(run/'audit.json',result);need(result['passed'],'gate sequence audit failed')
                    report['reply_runs'].append(dict(policy=policy,frames=len(result['metrics']['transactions']),
                        observed_words=[v.get('observed_word') for v in result['metrics']['transactions']],
                        maximum_release_ns=result['metrics']['maximum_release_ns'],audit_sha256=sha(run/'audit.json')))
            uart=compare_uart(pair);uart['metrics']['period_core_clocks']=256;uart['metrics']['period_ns']=6400
            save(out/(policy+'-uart.json'),uart);need(uart['passed'],'gate peer UART differs')
        need(all(sha(source/name)==digest for name,digest in hashes.items()),'snapshot changed')
        report['status']='passed';save(out/'source-manifest.json',hashes)
    except Exception as error:
        report.update(status='failed',error=repr(error));raise
    finally: save(out/'result.json',report)
    print(json.dumps(dict(status=report['status'],identity_cases=14,reply_frames=16)))

if __name__=='__main__': main()
