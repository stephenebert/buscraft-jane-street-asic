#!/usr/bin/env python3
"""Build portable C host and run declared digital RTL cases in a fresh directory."""
import argparse
import hashlib
import importlib.metadata
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
INPUTS=[HERE/name for name in ('run_rtl.py','host.c','host.h','eeprom_session.c','eeprom_session.h',
                             'generate_program.py','rtl_bridge.c','test_host_rtl.py')]
INPUTS += [ROOT/name for name in ('experiments/eeprom_breakpoint.py','tools/protocol_program.py',
           'tools/uart_program.py','src/project.v','src/programmable_output.v','test/tb.v',
           'test/test_programmable_output.py','test/test_eeprom_breakpoint.py')]
INPUTS.append(ROOT/'docs/archive/peripherals/eeprom-pico-preparation-plan.md')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2,sort_keys=True)+'\n')
def main():
    if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):
        raise ValueError('Python optimization is forbidden: test assertions must remain enabled')
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--preparation',action='store_true',help='Record uncommitted inputs as exploratory only')
    a=ap.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    before={str(p.relative_to(ROOT)):sha(p) for p in INPUTS}
    head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    if not a.preparation:
        for name,h in before.items():
            b=subprocess.check_output(['git','show',head+':'+name],cwd=ROOT)
            if hashlib.sha256(b).hexdigest()!=h:raise ValueError('Uncommitted input: '+name)
    report={'status':'incomplete','source_commit':head,'source_sha256':before,'exploratory':a.preparation,
            'scope':'Portable C host/model through public RTL pins with explicit digital controller, GPIO costs and packed complete-word capture. No RP2040 instructions, PIO/DMA hardware or analog behavior simulated.',
            'cocotb':importlib.metadata.version('cocotb'),'python':sys.version}
    suite=ROOT/'build/tools/oss-cad-suite'
    native_cc=Path(shutil.which('cc')).resolve()
    identities={}
    for name,path,args in (('cc',native_cc,['--version']),
                          ('iverilog',suite/'bin/iverilog',['-V']),
                          ('vvp',suite/'libexec/vvp',['-V'])):
        result=subprocess.run([str(path),*args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=15,check=True)
        identities[name]={'path':str(path),'sha256':sha(path),'version_output':result.stdout}
    report['tool_identity']=identities
    save(out/'report.json',report);commands=[]
    def run(label,cmd,env=None):
        commands.append(cmd);save(out/'commands.json',commands)
        with (out/(label+'.log')).open('w') as stream:
            r=subprocess.run(cmd,cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT)
        if r.returncode:
            report.update(status='failed',failure_stage=label,returncode=r.returncode,
                          failure_log_sha256=sha(out/(label+'.log')))
            save(out/'report.json',report)
            raise RuntimeError(label+' failed; preserved '+str(out/(label+'.log')))
    run('generate',[sys.executable,str(HERE/'generate_program.py'),str(out/'eeprom_program.h')])
    run('native_compile',[str(native_cc),'-std=c11','-O2','-Wall','-Wextra','-Werror','-fPIC','-shared',
         '-I'+str(HERE),'-I'+str(out),str(HERE/'eeprom_session.c'),str(HERE/'host.c'),str(HERE/'rtl_bridge.c'),'-o',str(out/'libeeprom_host.so')])
    make=out/'Makefile';make.write_text('\n'.join([
        'SIM=icarus','TOPLEVEL_LANG=verilog','TOPLEVEL=tb','COCOTB_TEST_MODULES=test_host_rtl',
        'VERILOG_SOURCES='+' '.join(str(ROOT/p) for p in ('src/programmable_output.v','src/project.v','test/tb.v')),
        'COMPILE_ARGS += -g2012','include $(shell cocotb-config --makefiles)/Makefile.sim','']))
    env=os.environ.copy()
    for k in ('COCOTB_TESTCASE','TESTCASE','COCOTB_TEST_FILTER','GATES','PYTHONHOME','VERILOG_SOURCES','SIM_BUILD','COCOTB_RESULTS_FILE','COCOTB_TEST_MODULES','MODULE','TOPLEVEL','SIM'):env.pop(k,None)
    env['PATH']=str(Path(sys.executable).parent)+os.pathsep+env.get('PATH','')
    env['PYTHONPATH']=os.pathsep.join(map(str,(HERE,ROOT,ROOT/'test')))
    env['EEPROM_HOST_LIBRARY']=str(out/'libeeprom_host.so');env['EEPROM_HOST_OUTPUT']=str(out)
    env['COCOTB_RANDOM_SEED']='20260927';env['PYTHONUNBUFFERED']='1'
    suite=ROOT/'build/tools/oss-cad-suite';xml=out/'results.xml';start=time.monotonic()
    run('simulation',['make','-C',str(out),'-f',str(make),'sim','PYTHON='+sys.executable,
         'COCOTB_RESULTS_FILE='+str(xml),'SIM_BUILD='+str(out/'sim_build'),
         'CMD='+str(suite/'bin/iverilog'),'ICARUS_BIN_DIR='+str(suite/'libexec')],env)
    tests=list(ET.parse(xml).iter('testcase'));assert len(tests)==1 and not any(tests[0].find(t) is not None for t in ('failure','error','skipped'))
    metrics=json.loads((out/'metrics.json').read_text())
    expected={'paired_instant','paired_busy','fixed_instant','fixed_busy','busy_no_retry','stale_choice',
              'capture_loss','ack_timeout','slower_hal','stopped_host','bus_not_idle','premature_done'}
    assert metrics['status']=='passed' and len(metrics['cases'])==12
    assert {c['id'] for c in metrics['cases']}==expected and all(c['passed'] for c in metrics['cases'])
    assert len(metrics['comparisons'])==2 and all(c['wire_bytes_acks_equal'] for c in metrics['comparisons'])
    assert before=={str(p.relative_to(ROOT)):sha(p) for p in INPUTS}
    report.update(status='passed',elapsed_seconds=time.monotonic()-start,metrics=metrics,
                  artifact_sha256={str(p.relative_to(out)):sha(p) for p in out.rglob('*') if p.is_file() and p.name!='report.json'})
    save(out/'report.json',report);print('PASS EEPROM C host / RTL:',out/'report.json',flush=True)
if __name__=='__main__':main()
