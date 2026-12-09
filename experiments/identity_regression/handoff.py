#!/usr/bin/env python3
"""Detached one-shot gate replay after successful source-bound physical completion."""
import argparse,hashlib,json,os,shutil,subprocess,sys,time,traceback
from datetime import datetime,timezone
from pathlib import Path
RTL={
 'src/flex_core.v':'99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5',
 'src/flex_loader.v':'6767da25c2a206116e5a3894d1fddc0edfca32e678a60ac2886901ccc2e3e117',
 'src/flex_top.v':'5b23fa519bdc061b959e2396bd9f692ce8db9b7269a8c497ba1487e496d4192f'}
SOURCES=list(RTL)+[
 'experiments/identity_regression/run.py','experiments/identity_regression/replay_controls.py',
 'experiments/identity_regression/PLAN.md','experiments/identity_readback/testbench.v',
 'experiments/identity_readback/run.py','experiments/reply_sequence/testbench.v',
 'experiments/reply_sequence/program.py','experiments/reply_sequence/run.py',
 'experiments/reply_sequence/audit.py','experiments/reply_sequence/timing_profiles.json',
 'experiments/max31855/audit.py','experiments/max31855/run.py',
 'tools/protocol_program.py','tools/hardware_profile.py','tools/uart_program.py','tools/reply_sequence.py',
 'test/Makefile','test/flex_submission_tb.v','test/build_clock.py',
 'test/test_flex_submission.py','test/test_routing_submission.py',
 'test/test_buscraft_submission.py','test/test_flex_boundaries.py']


def now():return datetime.now(timezone.utc).isoformat()
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    temporary=path.with_suffix(path.suffix+'.tmp');temporary.write_text(json.dumps(value,indent=2,sort_keys=True)+'\n');os.replace(temporary,path)
def need(value,message):
    if not value:raise ValueError(message)


def worker(args):
    root=args.root.resolve();out=args.output.resolve();physical=args.physical.resolve()
    lock=out/'worker.lock';fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    os.write(fd,(str(os.getpid())+'\n').encode());os.close(fd)
    state=dict(schema='identity-gate-handoff-v1',status='waiting_physical',pid=os.getpid(),started_utc=now(),
               physical_root=str(physical),completion=str(physical/'completion.json'),runs=[],retries=0)
    expected=json.loads((out/'source-manifest.json').read_text());deadline=time.monotonic()+args.timeout_hours*3600
    try:
        while True:
            state['updated_utc']=now();save(out/'status.json',state)
            completion=physical/'completion.json'
            if completion.exists():
                try:done=json.loads(completion.read_text())
                except json.JSONDecodeError:done={}
                if done.get('status')=='failed':raise RuntimeError('physical flow failed; gate replay not started')
                if done.get('status')=='passed':break
            if time.monotonic()>=deadline:raise TimeoutError('physical completion deadline reached; no replay started')
            time.sleep(args.interval)
        need(done.get('exit_code')==0 and done.get('inputs_unchanged') and done.get('main_unchanged'),'physical completion binding failed')
        need(all(sha(root/name)==digest for name,digest in expected.items()),'deferred source changed; refusing stale replay')
        prepared=json.loads((physical/'preparation.json').read_text())
        need(prepared['candidate_rtl_sha256']==RTL and prepared['fresh_synthesis'] and not prepared['initial_state_imported'],'candidate physical origin differs')
        need(all(sha(root/name)==digest and sha(physical/'input'/Path(name).name)==digest for name,digest in RTL.items()),'candidate RTL differs')
        netlist=physical/'runs/candidate/final/nl/tt_um_stephen_ebert_flex.nl.v';need(netlist.is_file(),'successful physical flow lacks final netlist')
        digest=sha(netlist)
        state.update(status='running_gate_tests',netlist=str(netlist),netlist_sha256=digest,
                     physical_completion_sha256=sha(completion),physical_preparation_sha256=sha(physical/'preparation.json'))
        save(out/'status.json',state)
        common=['--netlist',str(netlist),'--netlist-sha256',digest,'--physical',str(physical)]
        tasks=[('gate-regression','run.py'),('gate-controls','replay_controls.py')]
        failed=False
        for label,script in tasks:
            # Each distinct requested suite runs once. Failure does not retry it;
            # the independent second suite still supplies its own evidence.
            destination=out/label
            command=[sys.executable,'-B',str(root/'experiments/identity_regression'/script),
                     '--output',str(destination),*common]
            entry=dict(name=label,command=command,status='running',started_utc=now());state['runs'].append(entry);save(out/'status.json',state)
            with (out/(label+'.log')).open('x') as log:
                run=subprocess.run(command,cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=2100)
            entry.update(exit_code=run.returncode,status='passed' if run.returncode==0 else 'failed',
                         finished_utc=now(),log_sha256=sha(out/(label+'.log')))
            if (destination/'result.json').is_file():entry['result_sha256']=sha(destination/'result.json')
            failed |= run.returncode!=0
            save(out/'status.json',state)
        need(sha(netlist)==digest,'final netlist changed during gate replay')
        state.update(status='failed' if failed else 'passed',finished_utc=now())
    except Exception as error:
        state.update(status='failed',error=repr(error),finished_utc=now());traceback.print_exc()
    finally:save(out/'status.json',state)
    return 0 if state['status']=='passed' else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[2]);p.add_argument('--physical',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--worker',action='store_true')
    p.add_argument('--interval',type=int,default=30);p.add_argument('--timeout-hours',type=float,default=12)
    a=p.parse_args()
    if a.worker:return worker(a)
    root=a.root.resolve();out=a.output.resolve();physical=a.physical.resolve()
    need(root/'experiments/identity_regression' in out.parents and not out.exists(),'use fresh identity-regression handoff directory')
    need((physical/'preparation.json').is_file(),'physical run preparation missing')
    out.mkdir(parents=True);manifest={name:sha(root/name) for name in SOURCES};save(out/'source-manifest.json',manifest)
    need(all(manifest[name]==digest for name,digest in RTL.items()),'candidate RTL differs')
    frozen=out/'monitor-source.py';shutil.copyfile(Path(__file__),frozen)
    command=[sys.executable,'-u',str(frozen),'--worker','--root',str(root),'--physical',str(physical),'--output',str(out),
             '--interval',str(a.interval),'--timeout-hours',str(a.timeout_hours)]
    with (out/'worker.log').open('x') as log:
        process=subprocess.Popen(command,cwd=root,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    launch=dict(pid=process.pid,command=command,launched_utc=now(),monitor_sha256=sha(frozen),
                status_file=str(out/'status.json'),source_manifest_sha256=sha(out/'source-manifest.json'),
                behavior='Detached one-shot; wait completed successful CAD, run11gate tests and boundedgate controls once, no retries or RTL edits.')
    save(out/'launch.json',launch);print(json.dumps(launch))
    return 0

if __name__=='__main__':raise SystemExit(main())
