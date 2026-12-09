#!/usr/bin/env python3
"""Unmodified public-port 6+5 regressions, immutable offline runtime and inputs."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.reproduction_inputs import executable
BASE='9c9ca33e41893ab51810c647d0118c54be37b3cf'
IMAGE='sha256:8e342e08b49d88c02a480dfce0a3bddf28c2367f574a27988d0d6c63a8d0b434'
RTL={
 'src/flex_core.v':'99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5',
 'src/flex_loader.v':'6767da25c2a206116e5a3894d1fddc0edfca32e678a60ac2886901ccc2e3e117',
 'src/flex_top.v':'5b23fa519bdc061b959e2396bd9f692ce8db9b7269a8c497ba1487e496d4192f'}
TESTS=['test/Makefile','test/flex_submission_tb.v','test/build_clock.py',
       'test/test_flex_submission.py','test/test_routing_submission.py',
       'test/test_buscraft_submission.py','test/test_flex_boundaries.py']
# Exact unchanged acceptance files from BASE, also verifiable in source ZIPs.
TEST_SHA256 = {
    'test/Makefile':
        '44fa393dc685111ebb98270a2a870dc9d58d531a3520557bf9ac425c3ecb48b4',
    'test/flex_submission_tb.v':
        '4c2c42ab96e7001490cdffee6aa8539044f483bcd030463e6bd19ba04caa316b',
    'test/build_clock.py':
        'cd8a1782ee27e85efa467c3e68c0d112a3c67429fa64deb17a3eca9efbf31a91',
    'test/test_flex_submission.py':
        'f5a113920ef4bdb025a8264d023c4cb082008aa27ef3af080bdf9522400ea3e8',
    'test/test_routing_submission.py':
        '4eb133413017d4287b11ec9bf183aa94b63bb94a9f216abf057e4b2d898ddf50',
    'test/test_buscraft_submission.py':
        '88e700d2672e34e15a15f0509411a45ca3654525c0f6aa453b2b68199ce42649',
    'test/test_flex_boundaries.py':
        '60ee0af332509a6f73c7ce81cab8acad0a0e1fcd030ad4412501a252303da94a',
}
EXPECTED={
 'default':[
 ('test_flex_submission','both_engines_reach_upper_half_and_final_word'),
 ('test_flex_submission','stopped_clock_reset_invalidates_both_programs'),
 ('test_flex_submission','peer_loading_pause_and_fault_do_not_change_running_trace'),
 ('test_routing_submission','routes_permissions_and_conflict_preserve_peer'),
 ('test_routing_submission','stopped_clock_reset_restores_default_routes'),
 ('test_buscraft_submission','byte_operations_and_clock_contract')],
 'boundary':[
 ('test_flex_boundaries','wait_4095_has_exact_public_pin_interval'),
 ('test_flex_boundaries','limit_zero_clears_an_active_watchdog'),
 ('test_flex_boundaries','skipne_at_127_faults_without_wrapping'),
 ('test_flex_boundaries','unwritten_final_word_faults_and_releases_outputs'),
 ('test_flex_boundaries','rejected_paused_word_write_preserves_original_instruction')]}


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value): Path(path).write_text(json.dumps(value,indent=2,sort_keys=True)+'\n')
def need(value,message):
    if not value: raise ValueError(message)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--docker',default='docker')
    p.add_argument('--socket',type=Path,help='Optional local Docker Unix socket; otherwise use the active Docker context')
    p.add_argument('--netlist',type=Path)
    p.add_argument('--netlist-sha256')
    p.add_argument('--physical',type=Path)
    p.add_argument('--pdk',type=Path,default=Path(os.environ['PDK_ROOT']) if os.environ.get('PDK_ROOT') else None)
    args=p.parse_args();out=args.output.resolve()
    need(not out.exists(),'choose a new output directory')
    args.docker=str(executable(args.docker))
    need(bool(args.netlist)==bool(args.netlist_sha256)==bool(args.physical),'gate mode needs netlist, hash and physical root')
    need(not args.netlist or args.pdk is not None,'gate mode needs --pdk or PDK_ROOT')
    need(args.socket is None or args.socket.is_socket(),'--socket must be a local Docker Unix socket')
    out.mkdir(parents=True)
    report=dict(schema='identity-public-regression-v1',status='running',mode='gates' if args.netlist else 'rtl',
                clock_period_ps=25000,runtime=IMAGE,baseline=BASE,runs=[],network='none',
                scope='Unchanged public-port tests; functional simulation, no SDF/electrical timing claim.')
    snapshot=out/'source';docker=[args.docker]
    if args.socket is not None: docker+=['--host','unix://'+str(args.socket.resolve())]
    inputs={}
    def copy(source,name):
        dest=snapshot/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
        inputs[name]=sha(dest)
    def capture(command): return subprocess.check_output(command,cwd=ROOT,text=True).strip()
    try:
        inspect=json.loads(capture(docker+['image','inspect',IMAGE]))[0]
        need(inspect['Id']==IMAGE and inspect['Architecture']=='arm64' and inspect['Os']=='linux','runtime identity differs')
        save(out/'image-inspect.json',inspect)
        for name,digest in RTL.items():
            need(sha(ROOT/name)==digest,'candidate RTL changed: '+name);copy(ROOT/name,name)
        for name in TESTS:
            need(sha(ROOT/name)==TEST_SHA256[name],'test acceptance differs from baseline: '+name)
            copy(ROOT/name,name)
        for name in ('experiments/identity_regression/PLAN.md','experiments/identity_regression/run.py','tools/reproduction_inputs.py'):
            copy(ROOT/name,name)
        if args.netlist:
            netlist=args.netlist.resolve();physical=args.physical.resolve()
            need(netlist==physical/'runs/candidate/final/nl/tt_um_stephen_ebert_flex.nl.v','expected fresh final exported netlist')
            need(sha(netlist)==args.netlist_sha256,'netlist hash differs')
            prep=json.loads((physical/'preparation.json').read_text())
            need(prep['candidate_rtl_sha256']==RTL and prep['fresh_synthesis'] and not prep['initial_state_imported'],'physical candidate/source origin differs')
            for name,digest in RTL.items():
                need(sha(physical/'input'/Path(name).name)==digest,'physical input differs: '+name)
            copy(netlist,'gates/candidate.v')
            copy(physical/'preparation.json','gates/physical-preparation.json')
            copy(physical/'input-sha256.json','gates/physical-input-sha256.json')
            modeldir=Path('ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog')
            for filename,digest in {
                'sg13cmos5l_stdcell.v':'b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2',
                'sg13cmos5l_udp.v':'5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055'}.items():
                need(sha(args.pdk/modeldir/filename)==digest,'functional cell model differs')
                copy(args.pdk/modeldir/filename,str(Path('pdk')/modeldir/filename))
            report.update(netlist=str(netlist),netlist_sha256=args.netlist_sha256,physical=str(physical))
        report['source_hashes']=inputs;save(out/'source-manifest.json',inputs)
        for suite in ('default','boundary'):
            work=out/suite;work.mkdir()
            command=docker+['run','--rm','--pull','never','--network','none','--platform','linux/arm64',
                '--cpus','2','--memory','3g','--mount',f'type=bind,source={snapshot},target=/work,readonly',
                '--mount',f'type=bind,source={out},target=/out','--workdir','/out/'+suite,
                '--env','PYTHONDONTWRITEBYTECODE=1','--entrypoint','make',IMAGE,
                '-f','/work/test/Makefile','PROJECT_ROOT=/work','HARDWARE_PROFILE=flex-v3',
                'BUSCRAFT_CLOCK_PERIOD_PS=25000','SIM_BUILD=/out/'+suite+'/sim_build',
                'COCOTB_RESULTS_FILE=/out/'+suite+'/results.xml',
                'CMD=/opt/oss-cad-suite/bin/iverilog','ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
            if suite=='boundary': command+=['COCOTB_TEST_MODULES=test_flex_boundaries']
            if args.netlist: command+=['GATES=yes','NETLIST=/work/gates/candidate.v','PDK_ROOT=/work/pdk']
            print(report['mode']+': '+suite,flush=True)
            item=dict(suite=suite,command=command,status='running');report['runs'].append(item);save(out/'result.json',report)
            started=time.monotonic()
            with (work/'simulation.log').open('x') as log:
                proc=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=900)
            item.update(exit_code=proc.returncode,elapsed_seconds=time.monotonic()-started,log_sha256=sha(work/'simulation.log'))
            need(proc.returncode==0,'simulation failed; retained '+str(work/'simulation.log'))
            xml=ET.parse(work/'results.xml')
            cases=xml.findall('.//testcase')
            actual=[(c.attrib.get('classname'),c.attrib['name']) for c in cases]
            need(sorted(actual)==sorted(EXPECTED[suite]) and len(cases)==len(EXPECTED[suite]),'test inventory differs')
            need(all(c.find('failure') is None and c.find('error') is None and c.find('skipped') is None for c in cases),'test failure/error/skip')
            item.update(status='passed',passed=len(cases),cases=actual,xml_sha256=sha(work/'results.xml'),
                        simulator_sha256=sha(work/'sim_build/sim.vvp'))
            save(out/'result.json',report)
        need(all(sha(snapshot/n)==h for n,h in inputs.items()),'snapshot changed during execution')
        need(all(sha(ROOT/n)==h for n,h in RTL.items()),'candidate RTL changed during execution')
        report.update(status='passed',passed=sum(v['passed'] for v in report['runs']),inputs_unchanged=True)
    except Exception as error:
        report.update(status='failed',error=repr(error));raise
    finally: save(out/'result.json',report)
    print(json.dumps(dict(status=report['status'],mode=report['mode'],passed=report['passed'])))

if __name__=='__main__': main()
