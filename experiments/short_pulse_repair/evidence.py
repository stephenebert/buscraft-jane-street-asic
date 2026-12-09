# SPDX-License-Identifier: Apache-2.0
"""Source/observation packet, explicitly excluding all executable boot bytes."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pack(directory,archive):
    directory=Path(directory); archive=Path(archive)
    if archive.exists(): raise ValueError('refusing existing archive')
    paths=[]
    for p in directory.rglob('*'):
        if not p.is_file() or p.is_symlink(): continue
        rel=p.relative_to(directory)
        if any(x in rel.parts for x in ('rootfs','sim_build','artifacts','__pycache__')): continue
        if p.name in ('handler','rising','falling','both') or p.suffix in ('.ko','.o','.cmd','.gz'): continue
        if p.suffix not in ('.json','.py','.c','.h','.inc','.log','.txt','.md','.sh','.xml','.patch','.v') and p.name not in ('Kbuild','LICENSE','NOTICE','LICENSE.GPL-2.0'):
            continue
        paths.append(p)
    manifest={p.relative_to(directory).as_posix():dict(sha256=sha(p),bytes=p.stat().st_size) for p in sorted(paths)}
    index=dict(schema='short-pulse-repair-observation-packet-v1',files=manifest,
        excluded='Kernel, driver/fixture/guest executables, initramfs and rootfs bytes; binary digests and original full re-audit receipt retained.',
        packet_verifier_sha256=sha(__file__))
    index_path=directory/'observation-packet-index.json'
    with index_path.open('x') as stream: stream.write(json.dumps(index,indent=2)+'\n')
    with tarfile.open(archive,'w:gz') as tar:
        for p in paths+[index_path]: tar.add(p,arcname='short-pulse-repair/'+p.relative_to(directory).as_posix(),recursive=False)
    return dict(path=str(archive),sha256=sha(archive),bytes=archive.stat().st_size,files=len(paths)+1)


VERIFY_CODE = '''
import hashlib,json,re,sys
from pathlib import Path
from experiments.short_pulse_repair.audit import observer
from experiments.short_pulse_repair.patch import apply
from experiments.race_window.audit_console_v2 import normalize_console
from experiments.short_pulse_linux.audit import sha
def require(condition,message):
 if not condition: raise ValueError(message)
p=Path(sys.argv[1]); read=lambda n:json.loads((p/n).read_text())
freeze=read('freeze.json'); plan=read('plan.json'); recorded=read('audit.json')
require(sha(p/'plan.json')==freeze['plan_sha256'],'plan drift')
require(sha(p/'programs.json')==freeze['programs_sha256'],'program drift')
for name,digest in freeze['sources'].items(): require(sha(p/'sources'/name)==digest,'source drift: '+name)
for name,digest in freeze['build_files'].items(): require(sha(p/name)==digest,'build-file drift: '+name)
require(apply((p/'handler-controls/complete_fix/source.c').read_bytes())==(p/'candidate-source/pinctrl-mcp23s08.c').read_bytes(),'candidate source mismatch')
expected={(v,c['id']) for v in plan['variants'] for c in plan['cases']}
require(recorded['status']=='qualified' and recorded['qualified_cases']==18,'not qualified')
require(len(recorded['cases'])==18 and {(c['variant'],c['case_id']) for c in recorded['cases']}==expected,'case inventory mismatch')
observe,digest=observer(); require(digest==recorded['observer_sha256'],'observer identity differs')
specs={c['id']:c for c in plan['cases']}; frames=0
for r in recorded['cases']:
 case=p/'matrix'/(r['variant']+'-'+r['case_id'])
 for name,wanted in r['evidence_sha256'].items(): require(sha(case/name)==wanted,'evidence mismatch: '+name)
 ex=json.loads((case/'execution.json').read_text())
 require(ex['simulator_passed'] and ex['qemu_exit']==ex['simulator_exit']==0 and ex['infrastructure_error'] is None,'failed execution')
 obs=json.loads((case/'wire/observations.json').read_text())
 iso=json.loads((case/'wire/uart-isolated.json').read_text())
 console,_=normalize_console((case/'console.log').read_text())
 actual=observe(obs,r['variant'],specs[r['case_id']],console,iso)
 for key,value in actual.items(): require(value==r[key],'re-audit mismatch: '+case.name+'/'+key)
 require([int(x) for x in re.findall(r'^LI_EVENT id=(\\d+)',console,re.M)]==r['actual_event_ids'],'event sequence mismatch')
 frames+=actual['uart']['complete_frames']
require(frames==recorded['complete_uart_frames'],'UART total differs')
print(json.dumps(dict(status='passed',qualified_cases=18,complete_uart_frames=frames,
 observations_reaudited=True,boot_binary_bytes_rechecked=False,
 full_plan_acceptance=recorded['candidate_requirements'],requirement_mismatches=recorded['requirement_mismatches'])))
'''


def verify(archive):
    archive=Path(archive)
    with tempfile.TemporaryDirectory(prefix='short-pulse-repair-verify-') as tmp:
        destination=Path(tmp)
        with tarfile.open(archive,'r:gz') as tar:
            members=tar.getmembers()
            for member in members:
                path=Path(member.name)
                if path.is_absolute() or '..' in path.parts or not member.isfile(): raise ValueError('unsafe archive entry')
                if not path.parts or path.parts[0]!='short-pulse-repair': raise ValueError('wrong archive root')
            names=[m.name for m in members]
            if len(set(names))!=len(names): raise ValueError('duplicate archive member')
            tar.extractall(destination)
        restored=destination/'short-pulse-repair'
        index=json.loads((restored/'observation-packet-index.json').read_text())
        if index['packet_verifier_sha256']!=sha(__file__): raise ValueError('wrong packet verifier source')
        expected=set(index['files'])|{'observation-packet-index.json'}
        if {p.relative_to(restored).as_posix() for p in restored.rglob('*') if p.is_file()}!=expected: raise ValueError('archive inventory differs')
        for name,record in index['files'].items():
            path=restored/name
            if sha(path)!=record['sha256'] or path.stat().st_size!=record['bytes']: raise ValueError('archive hash mismatch: '+name)
        result=subprocess.run([sys.executable,'-B','-c',VERIFY_CODE,str(restored)],cwd=restored/'sources',capture_output=True,text=True)
        if result.returncode: raise ValueError('frozen-source observation re-audit failed: '+result.stderr[-3000:])
        return dict(schema='short-pulse-repair-packet-verification-v1',archive_sha256=sha(archive),files=len(expected),**json.loads(result.stdout))


if __name__=='__main__':
    parser=argparse.ArgumentParser(); sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('pack'); p.add_argument('directory',type=Path); p.add_argument('archive',type=Path)
    p=sub.add_parser('verify'); p.add_argument('archive',type=Path);p.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='pack': report=pack(args.directory,args.archive)
    else:
        report=verify(args.archive)
        with args.output.open('x') as stream: stream.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))
