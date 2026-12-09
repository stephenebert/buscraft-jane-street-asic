#!/usr/bin/env python3
"""Run local source-bound preparation checks; no physical USB devices are opened."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from build import inputs,ROOT,HERE

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2,sort_keys=True)+'\n')
def main():
    if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):raise ValueError('Optimization must remain disabled for tests')
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--output',type=Path,required=True)
    a=ap.parse_args();out=a.output.resolve()
    if out.exists():raise ValueError('Fresh output required; nothing overwritten')
    before=inputs();head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    for n,h in before.items():
        if hashlib.sha256(subprocess.check_output(['git','show',head+':'+n],cwd=ROOT)).hexdigest()!=h:raise ValueError('Uncommitted input: '+n)
    out.mkdir(parents=True);start=time.monotonic()
    report=dict(status='incomplete',source_commit=head,source_sha256=before,python=sys.version,
                pyserial_version=importlib.metadata.version('pyserial'),checks={},
                scope='Synthetic streams/waveforms, owned local OS PTYs, wiring and artifact packaging only; no USB device or board execution.')
    save(out/'report.json',report)
    stages=[('wiring','test_wiring.py','wiring.json'),('measurement','measurement_test.py','measurement/report.json'),
            ('collector','test_collect.py','collector/tests.json'),('evaluator','test_evaluate.py','evaluator/report.json'),
            ('case_package','test_prepare_case.py','case_package/tests.json')]
    commands=[]
    for name,script,rpath in stages:
        dest=out/rpath if name=='wiring' else out/name
        cmd=[sys.executable,str(HERE/script),'--output',str(dest)]
        commands.append(cmd);save(out/'commands.json',commands)
        try:
            with (out/(name+'.log')).open('w') as f:
                result=subprocess.run(cmd,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,timeout=120)
            if result.returncode:raise ValueError('Nonzero test exit '+str(result.returncode))
            data=json.loads((out/rpath).read_text())
            passed=data.get('passed') is True if name=='wiring' else data.get('status') in ('pass','passed')
            if not passed or data.get('skipped'):raise ValueError('Test report failed or skipped')
            report['checks'][name]={'report':rpath,'sha256':sha(out/rpath),'summary':{k:data[k] for k in ('status','passed','tests_run','failures','errors','skipped') if k in data},'cases':len(data.get('cases',[]))}
            print('PASS',name,flush=True)
        except Exception as exc:
            report.update(status='failed',failure_stage=name,error=str(exc));save(out/'report.json',report);raise
    if inputs()!=before:raise ValueError('Inputs changed during checks')
    report.update(status='passed',elapsed_seconds=time.monotonic()-start,
                  artifact_sha256={str(p.relative_to(out)):sha(p) for p in out.rglob('*') if p.is_file() and p.name!='report.json'})
    save(out/'report.json',report);print('PASS preparation checks:',out/'report.json',flush=True)
if __name__=='__main__':main()
