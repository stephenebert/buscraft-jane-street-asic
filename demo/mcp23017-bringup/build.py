#!/usr/bin/env python3
"""Cross-compile the declared Pico preparation images offline; never program them."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'demo'))
from setup_tools import SDK_REV,TINYUSB_REV

from targets import TARGETS

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2,sort_keys=True)+'\n')
def git(*args):return subprocess.check_output(['git',*map(str,args)],cwd=ROOT,text=True).strip()
def inputs():
    names=('build.py','CMakeLists.txt','targets.py','package_notices.py',
        'host_main.c','host.c','host.h','effect_session.c','effect_session.h','generate_program.py',
        'controller_bringup_main.c','controller_linux.c','controller_linux.h','controller_generate.py',
        'recorder_main.c','recorder_capture.c','recorder_capture.h','recorder_capture.pio')
    paths=[HERE/name for name in names]
    paths += [ROOT/p for p in ('LICENSE','NOTICE','demo/setup_tools.py','demo/package_firmware_notices.py',
        'demo/eeprom-pico/capture.c','demo/eeprom-pico/capture.h','demo/eeprom-pico/capture.pio',
        'demo/eeprom-bringup/probe_main.c','demo/eeprom-bringup/measurement_capture.c',
        'demo/eeprom-bringup/measurement_capture.h','demo/eeprom-bringup/measurement_capture.pio',
        'experiments/mcp23017_effect_firmware.py','experiments/mcp23017_debugfs_source.py',
        'experiments/mcp23x17_source.py','tools/protocol_program.py','tools/uart_program.py',
        'docs/archive/peripherals/mcp23017-board-plan.md','fpga/ulx3s-mcp/pin-map.json')]
    return {str(p.relative_to(ROOT)):sha(p) for p in paths}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--tools-record',type=Path,default=ROOT/'build/tools/demo-tools.json')
    ap.add_argument('--picotool-dir',type=Path,default=ROOT/'build/demo-host/_deps/picotool')
    ap.add_argument('--cmake',type=Path,default=ROOT/'.venv/bin/cmake')
    ap.add_argument('--preparation',action='store_true',help='Hash uncommitted inputs as exploratory')
    ap.add_argument('--source-dir',type=Path,default=ROOT/'build/auto-regression-sources')
    ap.add_argument('--license',type=Path,default=ROOT/'build/application-search-20261002/Linux-GPL-2.0.txt')
    a=ap.parse_args();out=a.output.resolve()
    if out.exists():raise ValueError('Output exists; choose a fresh directory. Nothing overwritten.')
    before=inputs();head=git('rev-parse','HEAD')
    for name,h in ([] if a.preparation else before.items()):
        if hashlib.sha256(subprocess.check_output(['git','show',head+':'+name],cwd=ROOT)).hexdigest()!=h:
            raise ValueError('Uncommitted build input: '+name)
    t=json.loads(a.tools_record.read_text());sdk=Path(t['pico_sdk']);toolbin=Path(t['toolchain_bin'])
    for folder,rev in ((sdk,SDK_REV),(sdk/'lib/tinyusb',TINYUSB_REV)):
        if git('-C',folder,'rev-parse','HEAD')!=rev or git('-C',folder,'status','--porcelain','--untracked-files=no'):
            raise ValueError('Expected clean pinned dependency: '+str(folder))
    picodir=a.picotool_dir.resolve();picotool=picodir/'picotool'
    if not (picodir/'picotoolConfig.cmake').is_file() or not picotool.is_file():
        raise ValueError('A prebuilt native picotool package is required; see README')
    compiler=toolbin/'arm-none-eabi-gcc';version=subprocess.check_output([str(compiler),'--version'],text=True).splitlines()[0]
    if '14.3.1' not in version:raise ValueError('Expected Arm GNU 14.3.Rel1 compiler')
    out.mkdir(parents=True);start=time.monotonic();fw=out/'firmware';commands=[]
    report={'status':'incomplete','exploratory':a.preparation,'source_commit':head,'source_sha256':before,'tools_record':t,
            'tools_record_sha256':sha(a.tools_record),'compiler_version':version,
            'compiler_sha256':sha(compiler),'picotool_sha256':sha(picotool),
            'cmake_version':subprocess.check_output([str(a.cmake),'--version'],text=True).splitlines()[0],
            'scope':'Native cross-compilation and dependency packaging. No RP2040 execution, physical timing, USB device detection or programming.'}
    save(out/'report.json',report)
    env=os.environ.copy();env['PATH']=str(a.cmake.resolve().parent)+os.pathsep+env.get('PATH','')
    def run(name,cmd):
        commands.append([str(x) for x in cmd]);save(out/'commands.json',commands)
        with (out/(name+'.log')).open('w') as stream:r=subprocess.run(cmd,cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT)
        if r.returncode:
            report.update(status='failed',failure_stage=name,returncode=r.returncode,
                          failure_log_sha256=sha(out/(name+'.log')))
            save(out/'report.json',report)
            raise RuntimeError(name+' failed; inspect preserved log')
        print('PASS:',name,flush=True)
    run('controller_sources',[sys.executable,str(HERE/'controller_generate.py'),'--source-dir',str(a.source_dir.resolve()),'--license',str(a.license.resolve()),'--output',str(fw/'generated/controller-source')])
    run('configure',[str(a.cmake),'-S',str(HERE),'-B',str(fw),'-DPICO_SDK_PATH='+str(sdk),
                     '-DPICO_TOOLCHAIN_PATH='+str(toolbin),'-DPICO_BOARD=pico','-DCMAKE_BUILD_TYPE=Release',
                     '-DPython3_EXECUTABLE='+sys.executable,'-Dpicotool_DIR='+str(picodir),
                     '-DFETCHCONTENT_FULLY_DISCONNECTED=ON'])
    run('compile',[str(a.cmake),'--build',str(fw),'--parallel','4'])
    run('size',[str(toolbin/'arm-none-eabi-size'),*[str(fw/(n+'.elf')) for n in TARGETS]])
    rows=(out/'size.log').read_text().splitlines()[1:]
    if len(rows)!=len(TARGETS):raise ValueError('Expected exactly declared size rows')
    sizes={}
    for line in rows:
        text,data,bss,total,hexsize,name=line.split();name=Path(name).stem
        if int(data)+int(bss)>232*1024 or int(text)>2*1024*1024:raise ValueError('Insufficient static memory headroom: '+name)
        sizes[name]={'text':int(text),'data':int(data),'bss':int(bss)}
    if set(sizes)!=set(TARGETS):raise ValueError('Wrong ELF inventory')
    for n in TARGETS:
        for ext in ('elf','bin','uf2'):
            if (fw/(n+'.'+ext)).stat().st_size<1000:raise ValueError('Missing/empty image')
    run('notices',[sys.executable,str(HERE/'package_notices.py'),'--build-dir',str(fw),'--output',str(out/'notices'),'--tools-record',str(a.tools_record.resolve())])
    if inputs()!=before:raise ValueError('Sources changed during build')
    firmware={str((fw/(n+'.'+e)).relative_to(out)):sha(fw/(n+'.'+e)) for n in TARGETS for e in ('elf','bin','uf2','elf.map')}
    report.update(status='passed',elapsed_seconds=time.monotonic()-start,targets=TARGETS,sizes=sizes,
                  firmware_sha256=firmware,
                  generated_program_sha256=sha(fw/'generated/mcp23017_program.h'),
                  generated_pio_sha256={p.name:sha(p) for p in fw.glob('*.pio.h')},
                  notices_manifest_sha256=sha(out/'notices/manifest.json'),
                  log_sha256={p.name:sha(p) for p in out.glob('*.log')})
    save(out/'report.json',report);print('PASS: declared Pico images:',out/'report.json',flush=True)
if __name__=='__main__':main()
